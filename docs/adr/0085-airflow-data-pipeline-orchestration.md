# 0085. Airflow as data-pipeline orchestrator

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The warehouse layering ([ADR-0082](0082-warehouse-data-layers.md)), star-schema model ([ADR-0083](0083-warehouse-star-schema-scd2.md)), and dbt transformation framework ([ADR-0084](0084-dbt-warehouse-transformations.md)) need an **orchestrator** — something that runs dbt builds on schedule, runs sensors that wait for upstream events, runs ML retrain pipelines, runs reverse-ETL pushes back to operational services, runs backfills, and tracks the success/failure of every job with notifications and observability.

Without an orchestrator, the warehouse becomes:

- A `cron` setup that fires `dbt run` periodically — no dependency awareness, no failure visibility, no retry logic, no backfill story
- A scattered set of cronjobs across hosts where some have died years ago and nobody noticed
- Pipeline failures discovered only when downstream dashboards are wrong

The orchestrator candidates in 2026:

1. **Apache Airflow** — the de-facto standard since 2015. Mature, large community, deep Kubernetes / Docker / cloud integration. DAGs as Python code. Web UI for visualisation.
2. **Prefect** — a more modern alternative, prides itself on Python-first ergonomics. Smaller adoption than Airflow.
3. **Dagster** — asset-oriented orchestrator with strong typing, integrated with dbt natively. Growing in modern data-platform circles.
4. **Argo Workflows** — Kubernetes-native, manifest-driven. Excellent for K8s; less natural for bare-host deployment.
5. **Cron + custom scripts** — minimum viable. Already rejected for warehouse use cases.

**Airflow is the industry default for this class of orchestration.** A decade of production use has already mapped its operational problem space: the documentation is deeper, the operator library larger, the failure modes publicly catalogued, and engineers who already know it are easy to find. Dagster and Prefect are technically strong but carry thinner ecosystems and smaller integration catalogues. Airflow is the conservative choice with the fewest unknowns.

## Decision

**Apache Airflow (open-source)** is the data-pipeline orchestrator. Airflow runs as part of `sportlegion_warehouse` per [ADR-0071](0071-service-decomposition-nine-services.md), with:

- **Scheduler** + **webserver** + **workers** as separate processes
- **Metadata database** in `sportlegion_warehouse_metadata_db` per [ADR-0072](0072-database-per-service.md) — Airflow's internal state of DAGs, runs, tasks, XComs
- **Executor** — `LocalExecutor` for development, `CeleryExecutor` (with RabbitMQ broker per [ADR-0079](0079-rabbitmq-topology.md)) for production
- **DAG files** in `sportlegion_warehouse/airflow/dags/` (Python files, version-controlled, reviewed via PR)
- **Secrets backend** — Vault per [ADR-0077](0077-secrets-management-vault.md), Airflow's HashiCorp Vault secrets backend
- **Web UI** behind Cloudflare Zero-Trust Access (admin-only)

### DAG categories

Airflow DAGs fall into five categories, each with distinct conventions:

| Category | Pattern | Examples |
|---|---|---|
| **Transformation** | Schedule-driven dbt invocations | `dbt_staging_hourly`, `dbt_marts_daily`, `dbt_snapshot_15min`, `dbt_test_30min`, `dbt_source_freshness_5min` |
| **Reverse ETL** | Push warehouse-derived data back to operational services | `push_high_value_users_to_notifications`, `push_at_risk_churn_to_marketing` |
| **Reconciliation** | Cross-system data quality | `reconcile_payments_oltp_vs_warehouse_hourly`, `reconcile_subscription_state_daily` |
| **ML retraining** | Periodic model fit + deploy | `retrain_churn_classifier_weekly`, `retrain_recommendation_model_daily` |
| **Operational** | Maintenance, backups, audits | `vacuum_warehouse_partitions_weekly`, `audit_log_archive_monthly`, `backup_metadata_db_daily` |

Each category lives under its own subdirectory in `sportlegion_warehouse/airflow/dags/`:

```
airflow/dags/
├── transformation/
│   ├── dbt_staging_hourly.py
│   ├── dbt_marts_daily.py
│   ├── dbt_snapshots_fast.py        # 15-min cadence dimensions
│   ├── dbt_snapshots_slow.py        # hourly cadence dimensions
│   ├── dbt_test_30min.py
│   └── dbt_source_freshness_5min.py
├── reverse_etl/
│   ├── push_high_value_users.py
│   └── push_at_risk_churn.py
├── reconciliation/
│   ├── reconcile_payments.py
│   └── reconcile_subscriptions.py
├── ml/
│   ├── retrain_churn_classifier.py
│   └── retrain_recommendation_model.py
└── operational/
    ├── vacuum_warehouse_partitions.py
    ├── audit_log_archive.py
    └── backup_metadata_db.py
```

### DAG conventions

**Naming**: `{category}_{purpose}_{cadence}` — e.g. `dbt_marts_daily`, `reconcile_payments_hourly`. The category and cadence are visible in the name.

**Tags**: every DAG has tags `{category}`, `{owner}`, `{sensitivity}`. Visible in Airflow UI; filterable. Tags include `data_engineering`, `pii` (if the DAG handles PII), `production_critical` (if downstream business depends on it), `ml`, etc.

**Schedule interval**: declared as `cron` expression or Airflow preset (`@hourly`, `@daily`). Avoid `@once` for production DAGs; use `schedule_interval=None` for trigger-only DAGs.

**Default arguments**: standardised across DAGs:

- `owner = 'data_engineering'`
- `retries = 2`
- `retry_delay = timedelta(minutes=5)` (exponential backoff configured per task)
- `email_on_failure = False` (we use Slack via `on_failure_callback`)
- `sla = timedelta(...)` per DAG, monitored via Airflow's SLA tracking
- `start_date` — fixed historical date, never changing (Airflow uses this for backfill)
- `catchup = False` for most DAGs (don't backfill on first run); `catchup = True` only for explicitly history-dependent DAGs

**Task structure**: each DAG uses **TaskGroups** for visual organisation:

```
dbt_marts_daily/
├── start_marker (DummyOperator)
├── source_freshness (BashOperator: dbt source freshness)
├── snapshot_group (TaskGroup)
│   ├── snapshot_user
│   ├── snapshot_service
│   └── snapshot_trainer
├── stg_group (TaskGroup)
│   ├── run_staging_models
│   └── test_staging_models
├── mart_group (TaskGroup)
│   ├── run_dim_models
│   ├── run_fact_models
│   └── run_aggregate_models
├── test_marts (BashOperator: dbt test --select marts)
├── docs_generate (BashOperator: dbt docs generate)
├── notify_success (PythonOperator: post to Slack)
└── end_marker (DummyOperator)
```

The visual DAG view in Airflow UI is legible to anyone — TaskGroups collapse and expand.

**Connections**: declared in Airflow UI / API, populated by Airflow's Vault secrets backend at runtime. No credentials in DAG code. Connections by name:
- `clickhouse_warehouse` — write access to warehouse
- `postgres_booking_replica` — read-only to booking replica (for reverse-ETL inputs)
- `vault_token` — for ad-hoc Vault operations
- `slack_data_alerts` — for `on_failure_callback` notifications

**Variables**: project-wide settings via Airflow Variables — `pii_hmac_key_version`, `default_warehouse_environment`, `feature_flag_*`. Sensitive values are stored in Vault; non-sensitive are Airflow Variables.

**XComs** (cross-task data passing): used sparingly. XCom payload size is metadata-DB-bound (large data must go through warehouse, not XCom). Common XComs: row counts, success flags, computed timestamps.

### Execution model

**Production**: `CeleryExecutor` with **RabbitMQ broker** (the same RabbitMQ cluster from [ADR-0079](0079-rabbitmq-topology.md), but separate vhost `airflow` to keep Airflow internal traffic isolated from application events). Worker pool of 8 processes per host, distributable across multiple hosts as load grows.

**Development**: `LocalExecutor` — runs in a single Airflow process, sufficient for dev / CI work.

**Why CeleryExecutor over KubernetesExecutor**: SportLegion is bare-host (per [ADR-0031](0031-active-active-application-deployment.md)), not Kubernetes. KubernetesExecutor would require K8s; CeleryExecutor uses RabbitMQ which we already have. Standard choice for non-K8s deployments.

### Sensors and triggers

Airflow's `Sensor` operators wait for external events. Used for:

- **`ExternalTaskSensor`** — wait for another DAG's task to succeed (e.g. `dbt_marts_daily` waits on `dbt_snapshots_slow`)
- **`HttpSensor`** — wait for an HTTP endpoint to return a specific status (e.g. before reverse-ETL, sensor checks that the target service is healthy)
- **`SqlSensor`** — wait for a SQL query to return a result (e.g. wait for staging materialisation to be fresh enough)

**Reschedule mode** (not poke mode) — sensors release worker slots between checks, avoiding worker starvation under high sensor count.

**Smart sensors** — Airflow's smart-sensor framework consolidates many similar sensors into one process. Used for high-volume sensor patterns.

### Backfills

Airflow's backfill capability is critical for warehouse work:

- A new fact added → backfill processes historical data through it
- A bug in a transformation fixed → backfill recomputes affected windows
- A new dimension added with SCD-2 → backfill creates initial historical versions

Backfill discipline:

- Always run via `airflow dags backfill --dry-run` first to see what will be re-run
- Production backfills are run via PR-reviewed scripts in `sportlegion_warehouse/airflow/scripts/backfills/`, not ad-hoc
- Backfill results are recorded in the metadata DB and audited
- Backfills that may produce duplicate data are gated by idempotency checks (using fact-table dedup keys)

### Reverse-ETL pattern

Reverse-ETL DAGs push warehouse-derived data back to operational services. Pattern:

1. Query warehouse for the relevant slice (e.g. `agg_high_value_users` for tenant X)
2. Diff against last-pushed state (stored in metadata DB or dedicated table)
3. POST changes to the consuming service's HTTP API (e.g. `sportlegion_notifications/v1/admin/cohorts/sync`)
4. Authenticate with a service-identity JWT per [ADR-0080](0080-service-to-service-auth.md), scope `cohort:write`
5. Record success / failure in metadata DB

Reverse-ETL **never** writes directly to another service's database — that violates [ADR-0002](0002-service-boundaries.md) and [ADR-0072](0072-database-per-service.md). Always goes through the consuming service's API.

### ML retraining pattern

ML DAGs follow:

1. **Data preparation** — query warehouse for training set, write to feature store (a designated ClickHouse table or external feature store)
2. **Training** — invoke training script (Python operator) that fits the model, evaluates on a holdout set, and writes model artefacts to object storage with a version tag
3. **Validation gate** — compare new model's metrics against current production model; abort if regression detected
4. **Deployment** — register the new model version in the model registry, optionally hot-reload via API call to the consuming service
5. **Notification** — Slack message with metrics summary and link to model artefact

Initial ML pipelines: churn classifier, class-recommendation model. More can be added as the AI service expands.

### Failure handling and notifications

- **Task retry**: 2 retries with exponential backoff (5min → 15min)
- **DAG retry**: not auto-retried; failures persist until manual intervention
- **`on_failure_callback`**: posts to `slack_data_alerts` channel with DAG, task, error, log link, owner tag
- **`on_success_callback`** for **production-critical** DAGs only — most success is silent
- **SLA monitoring**: Airflow's SLA system fires alerts when DAGs exceed expected runtime
- **Dead DAGs**: Airflow detects DAGs not running on schedule (heartbeat failure); platform alert

### Observability

- **Airflow UI**: visual DAG state, task logs, run history, manual trigger / mark-failed / clear capability
- **Prometheus metrics** via `airflow-statsd-exporter`: scheduler heartbeat, task durations, queue depth, worker utilisation
- **OpenTelemetry traces**: each task emits trace spans linked to the DAG run, integrated with the broader observability stack per [ADR-0018](0018-opentelemetry-collector.md)
- **Custom metrics**: business-meaningful metrics published by tasks (e.g. number of rows processed, reconciliation drift in basis points) into Prometheus via the `statsd-exporter` path

### Security

- **Webserver behind Cloudflare Zero-Trust Access**: SSO authentication, no public exposure
- **Role-based access**: Airflow's RBAC roles — Admin, Op (full DAG control), User (view-only), Viewer (limited view)
- **Connection secrets via Vault**: no plaintext credentials in metadata DB (Vault provides secret refs)
- **DAG code review**: every DAG change goes through PR review with attention to security-sensitive operations (PII handling, reverse-ETL targets, credentials)
- **Audit logging**: Airflow's audit log captures DAG triggers, manual runs, configuration changes — exported to Loki

### Local development

Each developer runs Airflow via `docker-compose` from `ops/docker/compose.dev.yaml`:
- Local Postgres for metadata DB (testcontainer — disposable)
- Local Redis for any Airflow caching
- Local ClickHouse with seed data
- Local Vault (in dev mode) for secrets

Developer workflow:
1. Create a new DAG file in `sportlegion_warehouse/airflow/dags/...`
2. `make airflow-dev-up` brings up the stack
3. Browse to `http://localhost:8080`, trigger DAG manually
4. Iterate on DAG code; Airflow auto-reloads
5. Write tests using `pytest` for DAG-import-time validation (every DAG must `airflow dags list` cleanly without errors)
6. Submit PR

### CI integration

PR check runs:
1. `pytest sportlegion_warehouse/airflow/tests/` — DAG-import tests, custom DAG validation tests
2. `airflow dags list` — confirms all DAGs parse
3. Lint check on Python (ruff) and on SQL embedded in DAGs (sqlfluff)
4. **No production credentials** in CI — DAG behaviour validated via mocks and stubs

### Deployment

Airflow runs as systemd-managed services on `sportlegion_warehouse` host(s):

- `airflow-webserver.service` — webserver
- `airflow-scheduler.service` — scheduler (one per cluster — Airflow 2.x supports HA-scheduler natively)
- `airflow-worker.service` — Celery workers (multiple instances)
- `airflow-triggerer.service` — async-trigger handler (Airflow 2.x feature)

Deployments via `git pull` + `airflow db migrate` + service reload. Zero-downtime deploy supported by Airflow 2.x's HA mode.

### Capacity

Initial sizing:
- 1 webserver, 2GB RAM
- 1 scheduler, 4GB RAM
- 4 workers, 4GB RAM each
- 1 triggerer, 1GB RAM
- Metadata DB Postgres: minimal (Airflow generates ~10K rows/day at this scale)

Scales up as DAG count and task volume grow.

## Consequences

**Easier:**

- **Industry-standard data orchestration.** The operator library covers our integration surface out of the box, and Airflow's failure modes are publicly documented rather than discovered in production.
- **Visibility into pipeline state.** Airflow UI shows what's running, what's failed, what's stuck — operators can intervene without reading logs.
- **Backfill is a first-class feature.** Schema changes, bug fixes, late-arriving data — Airflow handles backfills via standard mechanism.
- **Sensors enable event-driven pipelines.** ML retraining waits for upstream feature freshness; reverse-ETL waits for the target service to be healthy. No polling glue code.
- **DAG-as-code with version control.** Every change is in git; every change is reviewed; every change is reversible.
- **Secrets via Vault backend.** No DAG code sees credentials directly. Audit-friendly.

**Harder:**

- **Airflow operational complexity.** Webserver, scheduler, workers, triggerer, metadata DB — five process types to maintain. Mitigated by single-host deployment at the reference deployment's scale; higher throughput would distribute them.
- **Metadata DB growth.** Airflow's metadata DB grows with each task instance — at scale this is an ops concern (`airflow db clean` periodically). Schedule a cleanup DAG.
- **DAG file performance.** Airflow scheduler parses every DAG file every 30 seconds; DAGs with heavy import-time logic slow scheduler. Discipline: imports at top, no I/O at top level.
- **Python upgrade pain.** Airflow + dbt + provider packages have version constraints; Python upgrades are coordinated. Mitigated by uv lockfile and quarterly upgrade window.
- **Smart-sensor configuration nuance.** Smart sensors save resources but require careful pool configuration. Documented in operational runbook.
- **CeleryExecutor failure modes.** Celery worker dies → tasks stuck in queued state until worker recovers. Mitigated by worker auto-restart via systemd and visibility metrics.

## Alternatives considered

### Prefect

Modern Python-first orchestrator with cleaner ergonomics than Airflow. Decision rejected because:
- Smaller community and a thinner third-party integration catalogue in 2026
- Airflow is the industry default for this class of orchestration: deeper documentation, a larger operator library, and an operational problem space that has already been mapped by a decade of production use
- Prefect's advantages (Python-first, dynamic workflows) are subtle; Airflow's warts are well-documented and worked-around

Prefect has the better developer ergonomics; its ecosystem is thinner.

### Dagster

Asset-oriented orchestrator with native dbt integration and stronger typing than Airflow. Decision rejected because:
- Dagster + dbt is excellent — but Airflow + dbt is also excellent and more widely-used
- Dagster's asset-graph model overlaps with dbt's DAG; Airflow stays clear of dbt's domain (just invokes dbt as a black box), which is cleaner separation
- Dagster's industry recognition is growing but Airflow's is established

Dagster is worth re-evaluating in 2 years if it continues to gain ground.

### Argo Workflows

Kubernetes-native, manifest-driven. Decision rejected because:
- Bare-host deployment per [ADR-0031](0031-active-active-application-deployment.md), no K8s
- Argo's strengths (K8s native scheduling, manifest-driven) are unrealised on bare hosts

If the project ever migrates to K8s, Argo (alongside Linkerd per [ADR-0081](0081-service-mesh-not-adopted.md) re-evaluation) would be reconsidered.

### Cron + bash scripts

Decision rejected as analysed in Context — no observability, no dependency awareness, no backfill story, no failure handling.

### Cloud-managed orchestrators (AWS Step Functions, Google Cloud Composer)

Cloud-managed Airflow (Composer) or platform-specific orchestrators (Step Functions). Decision rejected — vendor lock-in, cloud-cost economics, and we're not on a single cloud anyway.

### dbt Cloud's job scheduler

dbt Cloud has a built-in scheduler. Decision rejected — dbt Cloud is rejected per [ADR-0084](0084-dbt-warehouse-transformations.md), and even with it, the scheduler covers only dbt jobs. Airflow handles non-dbt orchestration (reverse-ETL, ML, reconciliation, operational) too — broader scope.

### KubernetesExecutor with K8s migration

Run Airflow on K8s with KubernetesExecutor. Decision deferred — would be the natural choice if and when SportLegion migrates to K8s. CeleryExecutor on bare hosts is the immediate choice; KubernetesExecutor migration is a future consideration if the K8s decision flips.
