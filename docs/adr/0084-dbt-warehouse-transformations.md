# 0084. dbt for warehouse transformations

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The warehouse layering in [ADR-0082](0082-warehouse-data-layers.md) and the star-schema design in [ADR-0083](0083-warehouse-star-schema-scd2.md) require an implementation tool that supports:

- SQL-first transformations (the warehouse is in ClickHouse; SQL is its native interface)
- Lineage / DAG inference between transformations
- Testing data quality at each layer
- Documentation alongside code
- Schema evolution and version control of transformations
- SCD Type 2 snapshot mechanics
- CI integration for safe releases of warehouse changes

The choices in this space are roughly:

1. **Hand-written SQL + cron** — a folder of `.sql` files, scheduled by cron / Airflow. Simplest, but no lineage, no tests, no docs, no migration discipline. The "big-ball-of-SQL" failure mode mentioned in [ADR-0082](0082-warehouse-data-layers.md).

2. **dbt (data build tool)** — the de-facto standard transformation framework in modern data engineering. Models are SELECT statements wrapped in Jinja; dbt handles materialisation, dependency DAG inference, testing, snapshots, documentation. ClickHouse adapter (`dbt-clickhouse`) is mature and actively maintained.

3. **SQLMesh** — a newer dbt competitor with semantic-versioning of models, virtual-data-environment for dev, and stronger emphasis on column-level lineage. Promising but smaller community and a thinner ecosystem in 2026.

4. **Apache Beam / Spark / Flink** — code-based transformation in JVM languages. Massive overkill for a SQL-shaped warehouse; appropriate for streaming ETL or extreme scale.

5. **Custom Python transformations** — write transformations as Python code that emits SQL. Possible but reinvents what dbt provides; loses adoption advantages.

dbt is the **industry standard** in 2026, and standardness is itself the engineering argument here: a mature ClickHouse adapter, an ecosystem of packages and macros that already solve the common problems, documented failure modes, and a pool of engineers who can pick up the project without a bespoke onboarding. SQLMesh's advantages are real but come with a thinner ecosystem and fewer worked-through operational edge cases.

## Decision

**dbt Core (open-source) is the warehouse transformation framework**, with the `dbt-clickhouse` adapter targeting the ClickHouse warehouse from [ADR-0082](0082-warehouse-data-layers.md). dbt project lives in `sportlegion_warehouse/dbt/`, executed by Airflow per [ADR-0085](0085-airflow-data-pipeline-orchestration.md).

### Project structure

```
sportlegion_warehouse/dbt/
├── dbt_project.yml             # Project config — model paths, materialisations, vars
├── profiles.yml.example        # Connection profiles template (real profile in Vault)
├── packages.yml                # External dbt packages (dbt-utils, dbt-expectations, etc.)
├── models/
│   ├── staging/                # Layer 2 from ADR-0082
│   │   ├── booking/
│   │   │   ├── stg_users.sql
│   │   │   ├── stg_users.yml
│   │   │   ├── stg_bookings.sql
│   │   │   ├── stg_bookings.yml
│   │   │   ├── stg_services.sql
│   │   │   └── ... (one per source table)
│   │   ├── payments/
│   │   │   ├── stg_payment_intents.sql
│   │   │   ├── stg_subscriptions.sql
│   │   │   └── ...
│   │   ├── notifications/
│   │   ├── search/
│   │   ├── ai/
│   │   └── _staging__sources.yml   # source declarations referencing raw layer
│   ├── intermediate/           # Layer 2.5 from ADR-0082
│   │   ├── int_booking_with_payment_state.sql
│   │   ├── int_user_session_history.sql
│   │   └── ...
│   └── marts/                  # Layer 3 from ADR-0082
│       ├── core/
│       │   ├── dim_user.sql
│       │   ├── dim_user.yml
│       │   ├── dim_tenant.sql
│       │   ├── dim_location.sql
│       │   ├── dim_service.sql
│       │   ├── dim_trainer.sql
│       │   ├── dim_sport.sql
│       │   ├── dim_time.sql
│       │   ├── dim_membership_plan.sql
│       │   └── dim_payment_provider.sql
│       ├── facts/
│       │   ├── fact_booking_lifecycle.sql
│       │   ├── fact_payment.sql
│       │   ├── fact_subscription_lifecycle.sql
│       │   ├── fact_class_attendance.sql
│       │   ├── fact_ai_query.sql
│       │   ├── fact_tool_call.sql
│       │   ├── fact_notification_delivery.sql
│       │   └── fact_search_query.sql
│       └── aggregates/
│           ├── agg_daily_revenue.sql
│           ├── agg_weekly_active_users.sql
│           ├── agg_monthly_retention_cohorts.sql
│           └── ...
├── snapshots/                  # SCD Type 2 snapshots per ADR-0083
│   ├── snapshot_user.sql
│   ├── snapshot_service.sql
│   ├── snapshot_trainer.sql
│   ├── snapshot_location.sql
│   ├── snapshot_tenant.sql
│   └── snapshot_membership_plan.sql
├── tests/                      # Custom data tests
│   ├── assert_no_orphan_bookings.sql
│   ├── assert_revenue_reconciles.sql
│   ├── assert_tenant_isolation.sql
│   └── ...
├── macros/                     # Reusable Jinja macros
│   ├── tenant_filter.sql       # Common tenant-scoping macro
│   ├── soft_delete_filter.sql  # Common soft-delete-aware filter
│   ├── pii_hash.sql            # PII hashing macro
│   ├── current_dim_lookup.sql  # SCD-2 lookup helper
│   └── ...
├── seeds/                      # Static lookup data
│   ├── country_codes.csv
│   ├── currency_codes.csv
│   ├── sport_tier_mapping.csv  # per ADR-0061
│   └── _seeds.yml              # seed schema declarations
└── analyses/                   # Ad-hoc analyses (not part of warehouse build)
    ├── churn_cohort_analysis_2026q1.sql
    └── ...
```

### dbt configuration

`dbt_project.yml` declares the model materialisation policy:

| Folder | Default materialisation | Rationale |
|---|---|---|
| `models/staging/**` | `view` | Light transformations; computed on read; simplest invalidation |
| `models/intermediate/**` | `incremental` (table) | Heavier joins; materialisation amortises cost |
| `models/marts/core/**` (dimensions) | `table` | Full rebuild on dimension change; small tables |
| `models/marts/facts/**` | `incremental` | Append-mostly fact tables; incremental processing |
| `models/marts/aggregates/**` | `table` | Recomputed periodically; dashboards expect deterministic state |
| `snapshots/**` | `snapshot` (special) | dbt-managed SCD-2 |

ClickHouse-specific options in model configs:

- **Engine** — `MergeTree` for facts (sorted by `(tenant_id, time_sk)`), `ReplacingMergeTree` for staging models that may receive late updates, `AggregatingMergeTree` for aggregates
- **Order by** — designed per query pattern (most-common WHERE columns first)
- **Partition by** — `toYYYYMM(time_sk)` for fact tables enables partition pruning on date filters
- **TTL** — none on warehouse data (we keep history); some on staging that materialises only the recent window

### Snapshots — SCD Type 2 implementation

Each snapshot in `snapshots/` declares:

- **Source** — the staging model
- **Unique key** — natural key + `tenant_id`
- **Strategy** — `check` (compare specified columns) or `timestamp` (use a `updated_at` from source)
- **Tracked columns** — which attributes trigger version creation when changed

Example: `snapshot_user.sql` tracks `(preferred_location_id, locale, membership_tier_code)` from `stg_users`. Other column changes (last_login_at, etc.) do not trigger new versions — those are operational metadata, not analytical attributes.

dbt automatically maintains:
- `dbt_scd_id` — internal unique row id
- `dbt_updated_at` — when this row version was created
- `dbt_valid_from` — when this version became active
- `dbt_valid_to` — when this version was superseded (or `NULL` if current)

Marts dimensions (`dim_user.sql`) read from `snapshot_user`, add `user_sk` (surrogate UUID generated from `dbt_scd_id`), `is_current = (dbt_valid_to IS NULL)`, and clean column names for analyst-friendliness.

### Testing

dbt's testing framework supports four classes of test:

**1. Generic schema tests** declared in YAML alongside models:

For `stg_users`:
- `unique` on `user_id` per tenant — `(tenant_id, user_id)` must be unique
- `not_null` on `tenant_id`, `user_id`, `email_hash`
- `accepted_values` on `locale` — must be one of `en-US, fr-FR, de-DE, it-IT, hi-IN, ru-RU`
- `relationships` to `dim_tenant.tenant_id`

**2. Singular tests** — custom SQL in `tests/` that should return zero rows:

- `assert_no_orphan_bookings.sql` — every `fact_booking_lifecycle.user_sk` exists in `dim_user`
- `assert_revenue_reconciles.sql` — daily SUM(`fact_payment.amount_minor`) within 0.1% of upstream Postgres aggregate
- `assert_tenant_isolation.sql` — no fact row has `tenant_id` mismatching its FK dimensions

**3. dbt-utils package tests** — community-supported tests for common patterns:

- `dbt_utils.equal_rowcount(stg_bookings, raw_booking_bookings)` — staging count matches raw count (after deduplication)
- `dbt_utils.expression_is_true('amount_minor >= 0')` — domain invariant

**4. dbt-expectations package tests** — Great Expectations-style data quality:

- `expect_column_values_to_be_in_set('state', ['DRAFT','HOLD','CONFIRMED', ...])` — state column has only allowed values
- `expect_column_values_to_match_regex('email_hash', '^[a-f0-9]{64}$')` — email_hash is hex SHA256

Tests run on every dbt build via `dbt test`. Failed tests block deployment.

### Documentation

Every model has a YAML schema file declaring:

- **Description** — what this model represents in business terms
- **Column descriptions** — what each column means
- **Tests** — schema tests for the model
- **Meta** — owner team / data steward, sensitivity tier (PII, financial, public), upstream lineage

`dbt docs generate` produces a static documentation site rendering:

- Model lineage graph (visual DAG)
- Per-model description, column docs, sample data, test results
- Per-source description and refresh frequency
- Macro documentation

The doc site is built in CI and deployed to a static-hosting endpoint (Cloudflare Pages or similar) accessible to platform admins. New analysts find the warehouse documented when they need it, not in someone's head.

### Macros

Reusable Jinja macros in `macros/` capture project-specific patterns:

**`tenant_filter`** — applies tenant scoping to a query:
```jinja
{% macro tenant_filter(table_alias='') %}
  {% if table_alias %}{{ table_alias }}.{% endif %}tenant_id = {{ var('tenant_id') }}
{% endmacro %}
```
Used when running per-tenant analytical queries.

**`soft_delete_filter`** — adds `WHERE deleted_at IS NULL`:
```jinja
{% macro soft_delete_filter(table_alias='') %}
  {% if table_alias %}{{ table_alias }}.{% endif %}deleted_at IS NULL
{% endmacro %}
```

**`pii_hash`** — applies HMAC-SHA256 hashing:
```jinja
{% macro pii_hash(column) %}
  hex(HMAC('SHA256', {{ var('pii_hmac_key') }}, {{ column }}))
{% endmacro %}
```

**`current_dim_lookup`** — joins a fact to the dimension version valid at the fact's event time:
```jinja
{% macro current_dim_lookup(dim_alias, dim_table, fact_time_column) %}
  LEFT JOIN {{ dim_table }} {{ dim_alias }}
    ON {{ dim_alias }}.natural_key = ...
    AND {{ fact_time_column }} >= {{ dim_alias }}.dbt_valid_from
    AND ({{ dim_alias }}.dbt_valid_to IS NULL
         OR {{ fact_time_column }} < {{ dim_alias }}.dbt_valid_to)
{% endmacro %}
```

These macros enforce consistency — every model that needs the pattern uses the same implementation.

### Sources

`models/staging/_staging__sources.yml` declares the raw-layer sources:

```yaml
sources:
  - name: raw_booking
    database: sportlegion_warehouse_raw
    tables:
      - name: raw_booking_users
        description: CDC mirror of booking_db.users
        loaded_at_field: _warehouse_ingested_at
        freshness:
          warn_after: { count: 1, period: hour }
          error_after: { count: 6, period: hour }
      - name: raw_booking_bookings
      # ... one entry per CDC-mirrored table
```

`dbt source freshness` checks every source's loaded-at against the freshness policy. Stale sources trigger alerts — a stale `raw_booking_bookings` means CDC is not flowing from booking_db, which means the warehouse is silently behind.

### Profiles and credentials

`profiles.yml` is **not** committed to git. The real profile is rendered from a template at deploy time, with credentials sourced from Vault per [ADR-0077](0077-secrets-management-vault.md):

- **`dev` profile** — points at a development ClickHouse instance with a developer's personal warehouse_app credentials
- **`prod` profile** — points at production ClickHouse, credentials from Vault

CI uses a `ci` profile pointing at a testcontainer ClickHouse instance, with seed data fixtures.

### CI integration

On every PR touching `sportlegion_warehouse/dbt/`:

1. **Linting**: `sqlfluff lint` for SQL style compliance
2. **Compile check**: `dbt compile` — validates Jinja syntax, ref/source references resolve, macro signatures correct
3. **Test on subset**: `dbt build --select state:modified+ --defer --state ./prod-manifest` — builds only changed models and their downstream dependencies, against a CI ClickHouse with prod-like fixture data; runs all tests on those models
4. **Documentation check**: `dbt docs generate` succeeds (catches missing column docs)
5. **Source freshness**: not run in CI (production-only)

The PR cannot merge unless all of the above pass. Production deploy is via Airflow per [ADR-0085](0085-airflow-data-pipeline-orchestration.md).

### Deployment

dbt is invoked by Airflow operators (per [ADR-0085](0085-airflow-data-pipeline-orchestration.md)):

- **Hourly job**: `dbt run --select staging+` — refresh staging and downstream models
- **Daily job**: `dbt run --select +marts` — full marts rebuild including snapshots
- **Snapshot job**: `dbt snapshot` — every 15 minutes for fast-moving dimensions, every hour for slow-moving
- **Test job**: `dbt test --select source:* staging+` — every 30 minutes
- **Source-freshness job**: `dbt source freshness` — every 5 minutes

Results from each invocation (success / failure / skipped models, test results) are logged into the warehouse metadata DB (per [ADR-0072](0072-database-per-service.md) `sportlegion_warehouse_metadata_db`) and visible in Airflow UI.

### dbt packages used

From `packages.yml`:
- **`dbt-utils`** — `equal_rowcount`, `unique_combination_of_columns`, helper macros
- **`dbt-expectations`** — Great Expectations-style assertions
- **`dbt-codegen`** — boilerplate generation for staging-from-source
- **`dbt-clickhouse-utils`** (community) — ClickHouse-specific helpers

Pinned versions; updated quarterly.

## Consequences

**Easier:**

- **Industry-standard tooling.** Multi-layer models, snapshots, custom tests, docs, and macros are all first-class in dbt; none of them has to be built or maintained here.
- **Lineage is automatic and visual.** dbt-docs renders the entire DAG; tracing "where does this column come from" is a click, not an archaeological dig.
- **Tests catch regressions at build time.** Schema changes that break tests fail dbt-build before reaching production.
- **SCD Type 2 is a few lines of YAML.** dbt snapshots handle the mechanics (history table, valid_from/valid_to, change detection) — implementation cost of Type 2 is minimal.
- **Self-documenting warehouse.** Every model has descriptions; analysts onboard in days, not weeks.
- **Refactoring is safe.** Models can be renamed, moved between layers, decomposed — dbt's `ref()` discipline propagates changes; CI catches breakage.

**Harder:**

- **Jinja learning curve.** Macros and templating add a layer over plain SQL. Mitigated by the macro library being small and project-specific; most models are pure SQL.
- **dbt-clickhouse adapter quirks.** ClickHouse-specific syntax sometimes requires custom materialisations. Documented as needed; well-supported in the community.
- **Snapshot scheduling sensitivity.** Snapshots must run before downstream models that depend on them. Airflow dependency declaration handles this; misconfiguration leads to staleness.
- **Test verbosity.** YAML schema files have one entry per column; a fact with 30 columns has a long YAML. Mitigated by `dbt-codegen` for boilerplate generation.
- **Cold-start time.** First-time dbt build of full warehouse takes minutes (incremental cold-start). Subsequent runs are incremental and fast.
- **Vendor lock-in to dbt-ecosystem.** Migration away from dbt is a rewrite. Mitigated by writing dbt models in close-to-portable SQL where possible.

## Alternatives considered

### Hand-written SQL + cron

Decision rejected as analysed in Context — no lineage, no tests, no docs, no incremental discipline. Inadequate for a non-trivial warehouse.

### SQLMesh

Newer, has technical advantages (semantic versioning of models, virtual environments, column-level lineage). Decision deferred — SQLMesh in 2026 is interesting but smaller ecosystem; dbt has clearer industry mindshare. Re-evaluation in 18 months as SQLMesh matures.

### dbt Cloud (managed dbt)

dbt Cloud is the commercial managed offering with extra features (job scheduling UI, IDE, hosted docs). Decision rejected because:
- We already have Airflow per [ADR-0085](0085-airflow-data-pipeline-orchestration.md) for scheduling — duplicate
- Vendor lock-in to dbt Labs
- Cost; dbt Core is free and capable
- Self-hosted gives full control over secrets handling and CI integration

dbt Core is sufficient. dbt Cloud adds value only at large team scales.

### Dataform (Google's dbt-equivalent)

Solid product, GCP-native. Decision rejected — SportLegion is not GCP-bound; dbt is more portable.

### Custom Python transformations

Write transformations in Python. Decision rejected — reinvents dbt's wheel; loses standardisation benefit. SQL is the warehouse's native language; Python wrappers add indirection without proportional value.

### Spark / Flink for transformation

Decision rejected — appropriate for very-large-scale or streaming-first warehouses. SportLegion is batch-shaped, ClickHouse-native; SQL is the right interface.
