# 0082. Warehouse data layers — raw → staging → marts

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0035](0035-analytics-boundary-cdc.md) introduces the warehouse pipeline (Debezium CDC → RabbitMQ → ClickHouse → Grafana / Metabase) but does not specify the **internal layering** of the warehouse itself. The nine-service decomposition in [ADR-0071](0071-service-decomposition-nine-services.md) makes warehouse a first-class service (`sportlegion_warehouse`) with its own module layout per [ADR-0083](0083-warehouse-star-schema-scd2.md), [ADR-0084](0084-dbt-warehouse-transformations.md), [ADR-0085](0085-airflow-data-pipeline-orchestration.md).

Without explicit layering, warehouse code drifts toward two failure modes:

1. **Big-ball-of-SQL.** A single set of dashboard queries reads CDC tables directly, performing cleansing, joining, deduplication, and aggregation in one giant SELECT. Slow, untestable, opaque to data quality issues, and impossible to reason about lineage.

2. **One-off marts per dashboard.** Each dashboard owns its own SQL, gets its own tables, and duplicates business logic across dashboards. Schema changes in source systems break every dashboard independently. Reconciling "marketing's MRR" and "finance's MRR" becomes a meeting.

The industry-standard answer is the **layered warehouse model** — clean separation between raw replication, business-cleaned data, and analytics-ready marts. Each layer has different SLAs, different consumers, different change frequencies. The literature names vary (medallion: bronze / silver / gold; classic: raw / staging / marts; sometimes raw / cleaned / consumable). The substance is the same: source data flows through progressive refinement, each layer testable and consumable in its own right.

The decision needs to commit to a specific layer model, naming, schemas, retention, and the rules governing what flows where.

## Decision

The warehouse uses a **three-layer model**: `raw` → `staging` → `marts`, with an optional `intermediate` layer for complex transforms that benefit from materialisation between staging and marts.

All warehouse data lives in **ClickHouse**, with each layer represented as a separate ClickHouse database (analogous to a Postgres schema). Within each database, naming and conventions are uniform.

### Layer 1: `raw` — replication of source systems

**Purpose:** unchanged, append-only mirror of source-system tables and events. The raw layer is the warehouse's "source of truth from upstream" — never edited, only appended.

**ClickHouse database:** `sportlegion_warehouse_raw`

**What lives here:**

- **CDC mirrors** of every Postgres table from every service database (per [ADR-0072](0072-database-per-service.md)) — `raw_booking_users`, `raw_booking_bookings`, `raw_payments_payment_intents`, `raw_notifications_deliveries`, etc.
- **Event-stream snapshots** from RabbitMQ — every event published per [ADR-0078](0078-inter-service-event-taxonomy.md) is also persisted as a row in `raw_events_<exchange>`. This gives event-replay capability and a permanent history independent of consumer state.

**Conventions:**

- **Schema mirrors source 1:1.** Column names, types, casing — identical to the source. No renaming, no transformation, no cleaning.
- **Append-only.** Even if a row in source Postgres is updated, the raw table receives a new row representing the new state, not an in-place update. This is enforced by ClickHouse's MergeTree-with-ReplacingMergeTree-only-on-marts policy and by the CDC connector configuration.
- **Metadata columns added.** Every raw row gets `_cdc_op` (`INSERT` / `UPDATE` / `DELETE`), `_cdc_ts` (event timestamp from upstream), `_cdc_source` (source connector ID), `_warehouse_ingested_at` (warehouse-side ingest timestamp). The application columns are unchanged; metadata is `_`-prefixed for clear separation.
- **Retention: indefinite.** Raw is the historical record. Storage cost is bounded by table-level TTL only on extremely high-volume event streams (CDC of audit-log tables, for instance) — but only after careful consideration. Default = no TTL.
- **No business logic.** The raw layer does not know what a "successful booking" or a "completed payment" means. It just has rows.

**Owners:** Debezium connectors (CDC), RabbitMQ-to-ClickHouse loaders (events). Both are infrastructure components, not business logic.

**Consumers:** **only** the staging layer reads from raw. Dashboards, ad-hoc queries, ML pipelines all go through staging at minimum.

### Layer 2: `staging` — cleaned, typed, conformed

**Purpose:** raw data with mechanical cleansing applied — type casting, default-value normalisation, deduplication, deletion handling, locale-aware case folding. The staging layer is the **lowest-level "trustworthy" representation** of the data — anything above can rely on staging being correct.

**ClickHouse database:** `sportlegion_warehouse_staging`

**What lives here:**

- One staging model per raw source: `stg_users`, `stg_bookings`, `stg_payments`, `stg_subscriptions`, `stg_notifications_delivered`, `stg_class_instances`, etc.
- Staging models for each event stream: `stg_booking_events`, `stg_payment_events`, `stg_ai_events`, etc.

**Transformations applied (and only these):**

- **Soft-delete handling.** `WHERE _cdc_op != 'DELETE' OR _cdc_ts > now() - 365 days` — recent deletes preserved for backfill scenarios; long-deleted rows can be filtered out via materialisation cadence
- **Latest-version selection.** Each (`source_table`, `source_id`) tuple should appear once with its latest values — using `argMax(...)` aggregation per ClickHouse pattern, or via `ReplacingMergeTree` with `final` modifier
- **Type normalisation.** `"true"`/`"false"` strings → boolean; ISO 8601 strings → DateTime64(6, 'UTC'); JSON strings → JSON column
- **Locale-aware text canonicalisation.** Email lowercased; phone numbers in E.164; sport names matched against canonical list per [ADR-0061](0061-sport-catalog.md)
- **Tenant filtering.** Every staging row carries `tenant_id` (from the corresponding raw column); platform-level events that are tenant-scoped are joined to a tenant dimension here
- **PII separation.** Columns containing PII (email, phone, full name) are hashed for downstream use; raw values are filtered out unless the consumer has platform-admin scope. Hash is HMAC-SHA256 keyed by a Vault-managed secret
- **No business logic, no joins across services.** Staging models are 1:1 with raw sources. They do not know what a "fact" is.

**Conventions:**

- **Column naming.** snake_case, no leading `_`, no source-system prefixes (`booking_id` not `bk_booking_id`)
- **Materialisation.** Most staging models are **views** in dbt terminology — virtual tables computed on read. Heavy ones (e.g. event streams that need deduplication on the fly) are **incremental tables** updated by Airflow per [ADR-0085](0085-airflow-data-pipeline-orchestration.md)
- **Tests required.** Every staging model has `unique` test on the primary key, `not_null` test on FK columns, and at least one custom test specific to the source domain (e.g. `stg_payments` tests `amount_minor >= 0`)
- **Documentation required.** Every staging model has a YAML description; every column has a docstring. dbt-docs renders this for review

**Owners:** dbt staging models (per [ADR-0084](0084-dbt-warehouse-transformations.md)). Defined in `sportlegion_warehouse/dbt/models/staging/`.

**Consumers:** intermediate, marts, ad-hoc analytics for trusted consumers. **Not** consumed directly by dashboards — dashboards go through marts.

### Layer 2.5: `intermediate` — complex transforms (optional)

**Purpose:** when a transform spans multiple staging models in a way that produces a reusable building block (not a final mart, not a single source), it lives in intermediate. This layer is a **convenience layer** — not every project needs it, but it pays off when the same complex join appears in multiple marts.

**ClickHouse database:** `sportlegion_warehouse_intermediate`

**What lives here (examples):**

- `int_booking_with_payment_state` — joins `stg_bookings` and `stg_payments` to produce a single row per booking with payment status. Used by `fact_booking_lifecycle` and `fact_revenue_recognition` independently.
- `int_user_session_history` — flattens `stg_users`, `stg_external_identities`, `stg_auth_events` into a per-user session timeline. Used by analytics on retention, churn, login-friction.
- `int_class_attendance` — joins `stg_class_instances`, `stg_bookings`, `stg_attendance_events` to produce per-class attendance records.

**Conventions:**

- Naming: `int_` prefix for clarity
- Materialisation: `table` or `incremental` (intermediates are typically heavy enough to warrant materialisation)
- Tests: same rigor as staging
- **Not consumed by dashboards directly.** Same role as staging — a building block, not an answer.

### Layer 3: `marts` — star-schema fact and dimension tables

**Purpose:** the analytical model — fact and dimension tables shaped for star-schema queries per [ADR-0083](0083-warehouse-star-schema-scd2.md). This is the layer dashboards, BI tools, and ad-hoc analysts touch.

**ClickHouse database:** `sportlegion_warehouse_marts`

**What lives here:**

- **Fact tables**: `fact_booking_lifecycle`, `fact_payment`, `fact_subscription_lifecycle`, `fact_class_attendance`, `fact_ai_query`, `fact_notification_delivery`, `fact_search_query`, `fact_realtime_session`
- **Dimension tables**: `dim_user`, `dim_user_cohort`, `dim_tenant`, `dim_location`, `dim_service`, `dim_trainer`, `dim_sport`, `dim_time`, `dim_membership_plan`, `dim_payment_provider`
- **Aggregated marts** for common analytical questions: `agg_daily_revenue`, `agg_weekly_active_users`, `agg_monthly_retention_cohorts`

**Conventions:**

- Naming: `fact_` for facts, `dim_` for dimensions, `agg_` for pre-aggregated tables, `mart_` for product-specific composite marts (e.g. `mart_growth_dashboard`)
- Materialisation: `table` for dimensions, `incremental` for facts (with proper unique-key handling), `view` for aggregations that ClickHouse can compute fast
- Tests: same rigor as staging plus relationship tests (`fact_booking_lifecycle.user_sk` exists in `dim_user.user_sk`)
- Time scope: every fact carries `event_time_utc` and `event_date_local` — UTC for warehouse joins, local-time for display in tenant-specific dashboards
- SCD Type 2 dimensions (per [ADR-0083](0083-warehouse-star-schema-scd2.md)) carry `valid_from`, `valid_to`, `is_current`, `tenant_id` — fact tables join to the version of the dimension valid at fact time, not the current version

**Owners:** dbt marts models in `sportlegion_warehouse/dbt/models/marts/`.

**Consumers:** Grafana, Metabase, ad-hoc SQL by analysts, reverse-ETL pipelines.

### Cross-cutting: `seeds` and `snapshots`

**Seeds** are static lookup tables managed in version control as CSVs and loaded by dbt: country codes, currency codes, sport-tier mappings per [ADR-0061](0061-sport-catalog.md). Loaded into the staging or marts layer based on use.

**Snapshots** are dbt's SCD Type 2 mechanism per [ADR-0083](0083-warehouse-star-schema-scd2.md). They live in `sportlegion_warehouse/dbt/snapshots/` and produce SCD Type 2 versions of dimensions: `snapshot_user_dim`, `snapshot_service_dim`, etc. The marts layer's `dim_user`, `dim_service` join from these snapshots.

### Lineage and DAG

dbt automatically infers the DAG from `ref()` calls in models. The warehouse DAG looks like:

```
raw_*  →  stg_*  →  int_*  →  fact_* / dim_*
                       │
                       │
                       └→  agg_* / mart_*
```

`raw` → `stg` is dbt sources + staging models.
`stg` → `int` and `stg`/`int` → `marts` are dbt model dependencies.
`marts` → `agg` are aggregation marts using marts as inputs.

A change in raw schema only invalidates downstream materialisations that depend on the changed columns. dbt's `--select state:modified+` supports this propagation.

### Reverse ETL

Some marts feed back into operational systems — e.g. `agg_high_value_users` is consumed by `sportlegion_notifications` to target marketing campaigns. Reverse-ETL is implemented by Airflow DAGs per [ADR-0085](0085-airflow-data-pipeline-orchestration.md) that periodically read from marts and HTTP-POST to the consuming service's API. Not by direct DB write — that would violate [ADR-0002](0002-service-boundaries.md) (no privileged back-channel into another service's database).

## Consequences

**Easier:**

- **Clear lineage.** Any analytics result is traceable: `fact_revenue_today` ← `int_booking_with_payment_state` ← `stg_bookings` + `stg_payments` ← `raw_booking_bookings` + `raw_payments_payment_intents`. dbt-docs render this graph automatically.
- **Testable at every layer.** Raw correctness is checked by CDC connector health; staging correctness by dbt tests on staging models; marts correctness by dbt tests + dashboard validation. Each layer has its own quality gate.
- **Schema-change blast radius is contained.** Source-system schema change breaks raw, propagation requires explicit staging-layer adjustment. Marts and dashboards remain stable as long as staging is fixed.
- **Reusable transformations.** Intermediate layer captures cross-mart logic in one place. "What is a successful booking?" has one definition, used everywhere.
- **Consumer-appropriate access.** Analyst with read-only Metabase access sees marts. Data engineer debugging a quality issue can drill into staging or raw. Different access policies per layer at the ClickHouse permission level.

**Harder:**

- **Layer discipline.** Tempting to "just write a fact directly from raw" for a quick query. Resisted in code review — every fact reads from staging or intermediate, never raw.
- **Storage cost.** Three (or four) layers × every entity = several copies in ClickHouse. ClickHouse's compression mitigates (raw layers are CDC-style append-only, compress excellently), but it is still real cost.
- **Build time.** Full warehouse rebuild traverses all layers; on schema changes, can take minutes to hours depending on data volume. Mitigated by dbt incremental materialisations and by Airflow's parallelisation.
- **Layer choice for new transforms.** Should a new transform live in intermediate or in marts? A judgment call. Project conventions document this; code review enforces.
- **Lineage drift across systems.** Reverse-ETL outputs (data flowing back into operational services) are outside the dbt-DAG. Tracked separately by Airflow lineage logging.

## Alternatives considered

### Two-layer model (raw → marts)

Skip staging; marts read directly from raw. Decision rejected because:

- Every mart re-implements the same cleansing logic (deduplication, type normalisation, soft-delete filtering)
- Tests on cleansing happen N times across N marts instead of once in staging
- Marts become slow because they include staging-level work
- A schema change in source means N marts to update, not one staging model

The two-layer model is the failure mode that the layered approach explicitly fixes.

### Five-layer (raw → cleansed → conformed → marts → aggregates)

The "Bill Inmon" data warehouse model with explicit conformance layer between cleansed and marts. Decision rejected because:

- The conformance layer's value (master data management, slowly-changing-dimension handling) is captured by snapshots in dbt and the dimension layer in marts
- Five layers is over-engineering for a single-product warehouse; appropriate for enterprise data platforms with dozens of source systems
- Project complexity vs benefit ratio is wrong for SportLegion's scope

The three-layer model is the modern norm for medium-scale warehouses; aligned with industry consensus.

### Lakehouse (Iceberg / Delta Lake) instead of ClickHouse

Build the warehouse on object-storage table formats (Iceberg, Delta) with Trino / DuckDB query engines. Decision deferred — lakehouse is an excellent choice for very-large-scale warehouses with diverse query engines, but ClickHouse is operationally simpler and excellent for the analytical workload SportLegion has. If the warehouse ever needs federation across multiple query engines, lakehouse becomes attractive.

### Skip the warehouse, run analytics directly on Postgres replicas

Read replicas of each service's Postgres for analytics. Decision rejected because:

- Cross-service analytics requires cross-DB queries — not possible cleanly per [ADR-0072](0072-database-per-service.md)
- OLTP-shaped row-store schema is wrong for analytical queries (columnar store needed for aggregation performance)
- Read replicas still load OLTP cluster CPU; warehouse offload is the point

The warehouse is the right place for analytics; the layering question is internal to it.

### Single-database warehouse with one schema for everything

`sportlegion_warehouse` as a single database, layers represented only by table-name prefix. Decision rejected because:

- ClickHouse permission model is per-database; multi-layer access control is harder with single database
- Layer naming convention works but is fragile — accidentally querying `raw_*` from a dashboard happens
- Tooling (dbt, BI tools) handles multiple databases cleanly

Per-layer database is the cleaner choice; minimal operational difference.
