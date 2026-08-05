# sportlegion_warehouse

> Analytical platform — Debezium CDC into ClickHouse, dbt staging/intermediate/marts, Airflow orchestration, reverse-ETL, ML retraining.

**Language:** English · [Русский](README.ru.md)

## 1. Purpose and bounded context

`sportlegion_warehouse` is the **analytical data platform** of the company. It ingests row-level changes from every operational service via Debezium CDC, lands them in ClickHouse, transforms them through a layered dbt project into star-schema marts with SCD Type 2 dimensions, exposes the marts to BI / dashboards / reverse-ETL, and orchestrates everything via Airflow.

Bounded context covers:

- **CDC ingestion.** Debezium connectors per source Postgres database stream changes into the raw layer (per [ADR-0035](../docs/adr/0035-analytics-boundary-cdc.md)).
- **Layered dbt project.** `staging → intermediate → marts` per [ADR-0082](../docs/adr/0082-warehouse-data-layers.md) and [ADR-0084](../docs/adr/0084-dbt-warehouse-transformations.md), with ClickHouse adapter.
- **Star schema with SCD Type 2.** Fact tables (`fct_bookings`, `fct_payments`, `fct_class_attendance`, `fct_ai_interactions`, `fct_notification_deliveries`) and dimensions (`dim_users`, `dim_tenants`, `dim_resources`, `dim_classes`, `dim_locations`) with SCD Type 2 history via dbt snapshots (per [ADR-0083](../docs/adr/0083-warehouse-star-schema-scd2.md)).
- **Airflow orchestration.** CeleryExecutor with RabbitMQ broker (separate vhost from operational events), DAG library for ingestion, transformation, reverse-ETL, ML retraining (per [ADR-0085](../docs/adr/0085-airflow-data-pipeline-orchestration.md)).
- **Reverse-ETL.** Selected mart aggregates pushed back to operational services for derived metrics (e.g. user lifetime value, churn risk score, recommendation cache invalidation).
- **ML retraining pipelines.** Periodic feature-view rebuilds and embedding refreshes for `sportlegion_ai`.
- **BI surface.** Read-only ClickHouse access for dashboards (Metabase / Superset later phase).

This service has **no synchronous user-facing API**. It is a batch / streaming platform with internal Airflow UI for operators.

Out of scope: transactional writes (every fact comes from a source service), real-time UI updates (`sportlegion_realtime`), conversational AI (`sportlegion_ai` consumes warehouse outputs for offline training only).

## 2. Public surface

### REST API

None for end users. Internal interfaces:

- **Airflow web UI** at `https://airflow.<region>.sportlegion.internal` (staff JWT via SSO) for DAG monitoring and operator triggers.
- **dbt artifacts**: `manifest.json`, `catalog.json`, `run_results.json` published to object storage after each run; consumed by `dbt-docs` static site.
- **ClickHouse HTTP / native protocol** for BI tools and operator queries (read-only roles per role).

### Events published

Published to topic exchange `sportlegion.warehouse.events`:

- `warehouse.daily_load_completed.v1` — full daily transformation chain finished.
- `warehouse.feature_view_updated.v1` — ML feature view rebuilt; consumed by `sportlegion_ai` to refresh recommendation cache.
- `warehouse.dq_check_failed.v1` — dbt test failed; pages on-call data engineer.
- `warehouse.reverse_etl_pushed.v1` — reverse-ETL batch delivered to operational service.

### Events consumed

Consumed via Debezium CDC (not direct subscription to domain events — CDC is the boundary):

- CDC streams from each source Postgres database (`sportlegion_booking_db`, `sportlegion_payments_db`, `sportlegion_notifications_db`, `sportlegion_search_db`). AI and bot have no database to stream from ([ADR-0072](../docs/adr/0072-database-per-service.md)); what the warehouse needs from them arrives as events on the bus.
- Domain event topics consumed by ingestion DAGs that need event semantics rather than row state (e.g. `ai.skill_invoked.v1` for AI usage analytics).

### Real-time channels

None. The warehouse is batch + micro-batch; live signals are owned by `sportlegion_realtime`.

## 3. Dependencies

### Internal dependencies

- **Debezium** — CDC connectors per source Postgres (per [ADR-0035](../docs/adr/0035-analytics-boundary-cdc.md)).
- **ClickHouse cluster** — analytical store; star-schema marts, SCD Type 2 history (per [ADR-0083](../docs/adr/0083-warehouse-star-schema-scd2.md)).
- **dbt** — transformation framework (per [ADR-0084](../docs/adr/0084-dbt-warehouse-transformations.md)); project under [sportlegion_warehouse/dbt/](dbt/).
- **Airflow** — orchestration (per [ADR-0085](../docs/adr/0085-airflow-data-pipeline-orchestration.md)); DAGs under [sportlegion_warehouse/airflow/](airflow/).
- **RabbitMQ (separate vhost)** — Celery broker for Airflow CeleryExecutor; isolated from operational events vhost.
- **Object storage (MinIO/S3)** — dbt artifacts, Airflow logs, training-set snapshots, model checkpoints.
- **HashiCorp Vault** — credentials for source Postgres dynamic users, ClickHouse, MinIO, reverse-ETL targets (per [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).

### External dependencies

None directly. All sources, sinks, and orchestrators are internal.

## 4. Configuration

### Environment variables

Prefix `SPORTLEGION_WAREHOUSE_`, see [sportlegion_warehouse/config.py](config.py) for the typed schema. Required:

- `CLICKHOUSE_URL`, `CLICKHOUSE_USERNAME_REF`, `CLICKHOUSE_PASSWORD_REF` — analytical store access.
- `RABBITMQ_AIRFLOW_URL` — Celery broker (separate vhost).
- `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_ACCESS_KEY_REF`, `OBJECT_STORAGE_SECRET_KEY_REF` — artifact storage.
- `DEBEZIUM_KAFKA_CONNECT_URL` — Debezium / Kafka Connect REST endpoint for connector management.
- Per-source Postgres DSNs as `WAREHOUSE_SOURCE_<SERVICE>_DSN` for reconciliation jobs (read-only).

### Vault paths

- `secret/sportlegion/warehouse/clickhouse/credentials` — ClickHouse service accounts (writer, reader).
- `secret/sportlegion/warehouse/object-storage` — MinIO / S3 keys.
- `database/creds/warehouse-source-{service}-ro` — dynamic read-only credentials for each source Postgres database.
- `secret/sportlegion/warehouse/reverse-etl/{target_service}` — credentials for reverse-ETL push targets.

### Feature flags

Read from the central feature-flag store (per [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Warehouse-relevant flags include `reverse_etl_enabled`, `feature_view_rebuild_enabled`, `dbt_freshness_alerts_enabled`.

## 5. Local development

### Prerequisites

- Python 3.12 with the project's `uv` virtualenv (for orchestration code).
- Docker Compose stack: `clickhouse`, `kafka`, `kafka-connect` (with Debezium plugins), `airflow-webserver`, `airflow-scheduler`, `airflow-worker`, `rabbitmq`, `vault-dev`, `minio`, `otel-collector`.
- Source-service Postgres databases reachable (typically run all source services' compose stacks together).

### Running the service

```bash
docker compose up -d clickhouse kafka kafka-connect airflow-webserver airflow-scheduler airflow-worker rabbitmq vault-dev minio otel-collector
make warehouse-debezium-register
make warehouse-clickhouse-bootstrap
make dbt-deps
make dbt-seed
make dbt-run
```

There is no long-running Python service to start — the warehouse runs as Debezium connectors + ClickHouse + Airflow DAGs + dbt. The Airflow web UI is at `http://localhost:8080`.

### Running tests

```bash
make test svc=warehouse
make dbt-test
make warehouse-airflow-dag-test
```

dbt tests assert mart-level invariants; Airflow DAG tests validate task graph integrity and operator wiring.

### Migrations

There are **no Alembic-style migrations** for this service. Schema changes happen as:

- ClickHouse DDL via dbt model definitions (`{{ config(materialized='table') }}` for new marts).
- Debezium connector configuration via `make warehouse-debezium-register`.
- Airflow DAG code under [sportlegion_warehouse/airflow/dags/](airflow/).

## 6. SLOs and SLAs

`sportlegion_warehouse` is a **Tier 3** service (analytical / batch — operational systems are unaffected by warehouse downtime). Targets per [docs/quality-targets.md](../docs/quality-targets.md):

- Availability (Airflow UI): **99.5%**.
- CDC end-to-end lag p95: **≤5 minutes** from source commit to raw layer.
- Daily DAG completion: **≥99% on-time** (within 6h SLA window).
- Mart freshness: **≤4 hours** stale for Tier-1 marts (`fct_bookings`, `fct_payments`); ≤24 hours for Tier-2 marts.
- dbt test pass rate: **≥99%** rolling 7 days; failures page data-engineer on-call.
- RTO (full warehouse rebuild from CDC + snapshots): **≤24 hours**.
- RPO: **0** for source data (CDC captures every commit); analytical state is regenerable.

## 7. Cross-references

### Related ADRs

Warehouse architecture: [0035](../docs/adr/0035-analytics-boundary-cdc.md), [0082](../docs/adr/0082-warehouse-data-layers.md), [0083](../docs/adr/0083-warehouse-star-schema-scd2.md), [0084](../docs/adr/0084-dbt-warehouse-transformations.md), [0085](../docs/adr/0085-airflow-data-pipeline-orchestration.md).

Cost and observability: [0018](../docs/adr/0018-opentelemetry-collector.md), [0030](../docs/adr/0030-load-testing-methodology.md), [0033](../docs/adr/0033-cost-model-methodology.md).

Platform and infrastructure: [0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0086](../docs/adr/0086-capacity-planning-baseline.md), [0087](../docs/adr/0087-multi-region-data-residency.md), [0089](../docs/adr/0089-wireguard-mesh-network.md).

Inter-service contracts: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### System documentation

- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — runtime topology and service map.
- [docs/DESIGN.md](../docs/DESIGN.md) — domain model, invariants, data flows.
- [docs/ROADMAP.md](../docs/ROADMAP.md) — phased delivery plan.
- [docs/quality-targets.md](../docs/quality-targets.md) — SLO / SLI / SLA catalogue.
- [docs/adr/](../docs/adr/) — full ADR index.
