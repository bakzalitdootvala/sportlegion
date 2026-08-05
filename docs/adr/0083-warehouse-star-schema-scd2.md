# 0083. Warehouse star schema with SCD Type 2 dimensions

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0035](0035-analytics-boundary-cdc.md) targets a warehouse with `fact_booking_lifecycle`, `fact_payment`, `fact_ai_query`, `fact_tool_call`, `fact_subscription_lifecycle` and dimensions `dim_location`, `dim_trainer`, `dim_service`, `dim_sport`, `dim_user_cohort`, `dim_time`. [ADR-0082](0082-warehouse-data-layers.md) places these in the marts layer of the warehouse.

What is missing is the **modelling discipline** that turns a list of table names into a coherent analytical schema:

- **Star-schema modelling rules** — what counts as a fact, what counts as a dimension, how grain is chosen, how surrogate keys work, how late-arriving facts and out-of-order events are handled.
- **Slowly-Changing-Dimension strategy** — when a user changes their preferred location, when a service's price changes, when a trainer is reassigned to a different specialty, how the warehouse preserves history.
- **Time handling** — UTC vs local time, fiscal calendars, daylight savings transitions.
- **Multi-tenancy in the warehouse** — facts and dimensions need to encode `tenant_id` per [ADR-0073](0073-multi-tenancy-organization.md).
- **Consistency with operational source-of-truth** — facts must reconcile to OLTP totals; reconciliation discipline matters.

The star-schema approach was popularised by Ralph Kimball in the 1990s and remains the dominant pattern for analytical warehouses 30 years later. Its strengths — denormalised dimensions for fast joins, fact tables as long thin event streams, surrogate keys that absorb source-system identifier changes — are well-matched to ClickHouse's performance characteristics. SCD Type 2 (preserving historical versions of dimension rows) is the corresponding pattern for capturing temporal change.

## Decision

Marts use **dimensional modelling (Kimball star schema)** with **surrogate keys**, **SCD Type 2 on key dimensions**, **conformed dimensions across facts**, and **explicit grain declaration per fact table**. Time-handling uses **UTC for warehouse joins** and **local-time-derived columns for display**.

### Surrogate keys

Every dimension has a **surrogate key** — a warehouse-managed sequential integer (or UUID) — distinct from the source-system natural key.

For dimension `dim_user`:

| Column | Source | Purpose |
|---|---|---|
| `user_sk` | warehouse-generated UUID | Surrogate key, used in fact-table FK references |
| `user_id` | from source `users.id` | Natural key, identifies the source-system row |
| `tenant_id` | from source | Tenant scope |
| `valid_from` / `valid_to` / `is_current` | warehouse-managed | SCD Type 2 versioning |
| ... business attributes | from source | The actual user data |

When a user's `preferred_location_id` changes:

- **SCD Type 2:** a new row in `dim_user` is created with a fresh `user_sk`, the new `preferred_location_id`, `valid_from = now`, `is_current = true`. The previous row's `valid_to = now`, `is_current = false`.
- A fact-table FK insertion at this moment uses the **new** `user_sk`. A fact-table FK pointing to a fact from before the change continues to point to the **old** `user_sk` — preserving the historical truth.

Surrogate keys decouple the warehouse from source-identifier changes (e.g. if booking ever migrates from int IDs to UUIDs, fact tables don't break — they reference surrogate keys generated at SCD-2 snapshot time).

### Dimensions and their SCD strategy

| Dimension | SCD Type | Rationale |
|---|---|---|
| `dim_user` | **Type 2** | User attributes change (preferred_location, locale, membership_tier, contact_channel). History matters — "was this user a premium customer when they made this booking?" |
| `dim_user_cohort` | **Type 2** | Cohort definition (acquisition_channel, first_booking_date, lifetime_segment) is itself derived; changes when business rules change |
| `dim_tenant` | **Type 2** | Tenant attributes change (plan_code, billing_tier, status). Historical attribution requires Type 2 |
| `dim_location` | **Type 2** | Location attributes change rarely (rebrand, relocation, type change). Type 2 captures these for accurate historical reporting |
| `dim_trainer` | **Type 2** | Trainer's specialty / certifications / location can change. "Which sport was this trainer certified in when this booking happened?" requires Type 2 |
| `dim_service` | **Type 2** | Services change price, format, capacity over time. Critical for revenue analytics — old bookings keep their old price |
| `dim_membership_plan` | **Type 2** | Plan pricing and benefits change over time. Historical billing analysis requires Type 2 |
| `dim_sport` | **Type 1** | Sport catalog ([ADR-0061](0061-sport-catalog.md)) is closed-vocabulary; changes are corrections to definitions, not historical versioning. Overwrite is fine |
| `dim_time` | **Type 1** (immutable) | Time dimension is purely calculated; rebuilt from scratch at warehouse init, never updated |
| `dim_payment_provider` | **Type 1** | Provider catalog rarely changes; corrections only |

For Type 2 dimensions, the implementation is **dbt snapshots** per [ADR-0084](0084-dbt-warehouse-transformations.md). Snapshot files in `sportlegion_warehouse/dbt/snapshots/` declare:

- The source table (from staging)
- The unique key (natural key + tenant_id)
- The strategy (`check` — compare specific columns; or `timestamp` — use a `updated_at` column)
- The columns to track for change

dbt automatically maintains `dbt_valid_from`, `dbt_valid_to`, `dbt_scd_id` columns. The marts layer's dimension models (`dim_user`, `dim_service`) read from these snapshots and add the surrogate key, business-friendly column names, and any computed attributes.

### Fact tables — grain, keys, measures

Every fact table has an **explicit grain declaration** in its dbt YAML — the lowest level of detail one row represents.

| Fact table | Grain | Surrogate key | Foreign keys (to dimensions) | Measures |
|---|---|---|---|---|
| `fact_booking_lifecycle` | One row per booking state transition | `booking_lifecycle_sk` | `user_sk`, `tenant_sk`, `location_sk`, `service_sk`, `trainer_sk`, `time_sk_event`, `time_sk_session_start` | `revenue_minor`, `currency_code`, `state_from`, `state_to`, `state_duration_seconds` |
| `fact_payment` | One row per payment intent state transition | `payment_sk` | `user_sk`, `tenant_sk`, `payment_provider_sk`, `time_sk` | `amount_minor`, `currency_code`, `fees_minor`, `state` |
| `fact_subscription_lifecycle` | One row per subscription state transition (created, paid, paused, resumed, cancelled, expired) | `subscription_lifecycle_sk` | `user_sk`, `tenant_sk`, `membership_plan_sk`, `time_sk` | `mrr_minor`, `currency_code`, `state` |
| `fact_class_attendance` | One row per booking-attendance check-in | `attendance_sk` | `user_sk`, `tenant_sk`, `class_sk`, `service_sk`, `trainer_sk`, `location_sk`, `time_sk` | `was_no_show` (boolean), `attended_minutes` |
| `fact_ai_query` | One row per AI query (request → response) | `ai_query_sk` | `user_sk`, `tenant_sk`, `model_sk`, `time_sk` | `tokens_input`, `tokens_output`, `latency_ms`, `safety_verdict`, `cost_microcents` |
| `fact_tool_call` | One row per AI tool invocation | `tool_call_sk` | `ai_query_sk` (parent fact), `tool_sk`, `time_sk` | `latency_ms`, `success` |
| `fact_notification_delivery` | One row per delivery attempt (one notification → may produce multiple rows for retries) | `delivery_sk` | `user_sk`, `tenant_sk`, `template_sk`, `channel_sk`, `time_sk` | `delivered`, `latency_ms`, `bounce_reason` |
| `fact_search_query` | One row per search query | `search_sk` | `user_sk` (or null for anon), `tenant_sk`, `time_sk` | `result_count`, `clicked_position`, `latency_ms` |

Grain is **never** mixed within a fact table — `fact_booking_lifecycle` does not also contain "session" or "user" rows. If two grains coexist, they get separate fact tables.

### Fact table types

Following Kimball's three-fact-table-types canonical model:

- **Transaction facts** (most fact tables here) — one row per discrete event, immutable once written
- **Periodic snapshot facts** — daily/weekly aggregates of state at end-of-period (e.g. `fact_subscription_state_daily` would be a periodic snapshot capturing each subscription's status each day; a useful future addition for cohort analysis)
- **Accumulating snapshot facts** — one row per long-running process (booking lifecycle from creation through completion), updated as the process progresses

`fact_booking_lifecycle` could be modelled as either transaction (one row per state-change event) or accumulating snapshot (one row per booking, updated on each state change). **Decision: transaction-fact** — append-only, immutable rows, simpler to ingest, simpler to reason about. Accumulating snapshots risk in-place updates that complicate ClickHouse materialisation. Aggregations that need a "current state" view are computed in `agg_*` marts.

### Conformed dimensions

A **conformed dimension** is one shared identically across multiple fact tables — `dim_user` is the same `dim_user` whether joined from `fact_booking_lifecycle` or `fact_payment` or `fact_search_query`.

Conformance is enforced by dbt-tests:

- Foreign-key tests on every fact (`fact_booking_lifecycle.user_sk` exists in `dim_user.user_sk`)
- A "no parallel dimensions" rule — there is one `dim_user`, not `dim_user_for_booking` and `dim_user_for_payment`

This makes cross-fact analyses possible: "of users who made a booking, what fraction also paid for a subscription?" — single SQL across `fact_booking_lifecycle` and `fact_subscription_lifecycle` joined via shared `dim_user`.

### Time dimension (`dim_time`)

`dim_time` is special — purely calculated, indexed by minute granularity, with derived attributes:

| Column | Example | Use case |
|---|---|---|
| `time_sk` | `20260426143000` | Surrogate key, joined from facts |
| `ts_utc` | `2026-04-26 14:30:00 UTC` | Canonical UTC timestamp |
| `date_local_utc` | `2026-04-26` | Date portion (UTC); used when location-tz-aware date isn't needed |
| `hour_of_day` | `14` | Hourly aggregates |
| `day_of_week` | `Sunday` | Weekly patterns |
| `is_weekend` | `true` | Weekend-vs-weekday cuts |
| `is_holiday_fr`, `is_holiday_de`, `is_holiday_it`, `is_holiday_us`, `is_holiday_in` | per operating country | Holiday calendars, one flag per country we operate in ([ADR-0087](0087-multi-region-data-residency.md)). `is_holiday_in` needs care: several Indian public holidays are state-declared and lunar-dated, so the column is populated per-state for the operating state (Maharashtra for Mumbai) rather than nationally |
| `iso_week` | `2026-W17` | Weekly cohorting |
| `iso_year_month` | `2026-04` | Monthly aggregations |
| `quarter` | `2026-Q2` | Quarterly reporting |
| `fiscal_quarter` | `2027-Q1` (if fiscal year ≠ calendar) | Finance-aligned reporting |

Built once per minute granularity from a Python script run by Airflow per [ADR-0085](0085-airflow-data-pipeline-orchestration.md), populating decades into the future. Storage is small (~5 MB per decade).

### Local-time vs UTC

Each fact also carries:
- `event_time_utc` — the UTC instant
- `event_date_local` — date in the **location's** timezone (looked up via `dim_location.timezone`)

Reasons:
- **Joins use UTC.** Cross-fact joins, time-window queries, etc. always use `time_sk` which references UTC.
- **Display uses local.** A revenue dashboard for the Paris location shows revenue per Paris-local-day. `event_date_local` lets dashboards filter on local dates without timezone conversion every query.

Daylight-savings transitions are handled correctly because `time_sk` references the canonical UTC instant; `event_date_local` is computed via standard timezone library at fact-write time and is stable.

### Late-arriving facts

When a fact arrives with an event timestamp earlier than already-warehouse'd facts (delayed event, replay scenarios), it is inserted normally. The fact table is sorted by `time_sk` for ClickHouse; out-of-order inserts are merged correctly by MergeTree.

For SCD Type 2 dimensions, late-arriving facts pose a question: "should this fact reference the dimension version that was active at fact time?" Yes — the lookup is by `valid_from <= fact_time < valid_to`. dbt snapshots support this lookup pattern naturally.

### Multi-tenancy in the warehouse

Every fact and every dimension carries `tenant_id`. Cross-tenant queries are explicit (no implicit aggregation across tenants). RBAC at ClickHouse level scopes per-user / per-role queries to specific `tenant_id` values:

- Tenant-scoped analyst (analyst at the operator's company) — RBAC limited to `tenant_id = '<theirs>'`
- Platform analyst (SportLegion staff) — full access
- Application service queries (e.g. `sportlegion_realtime` querying `agg_class_capacity_by_hour`) — scope by their JWT's `tnt` claim

### Reconciliation

Periodic reconciliation jobs compare warehouse aggregates with operational system aggregates:

- `SELECT SUM(amount) FROM payments_db.payment_intents WHERE state='succeeded'` ≈ `SELECT SUM(amount_minor)/100 FROM fact_payment WHERE state='succeeded'`
- Tolerance: < 0.1% drift (timing, currency-conversion rounding); alert if exceeded

Reconciliation runs hourly via Airflow per [ADR-0085](0085-airflow-data-pipeline-orchestration.md). Reconciliation discrepancies are P1 incidents.

## Consequences

**Easier:**

- **Grain and history are explicit.** SCD Type 2 dimensions, conformed keys, and a declared grain per fact table mean a query's answer does not depend on when it was run; dbt-docs renders the model so the definitions stay discoverable.
- **Historical analyses are correct.** "What was the revenue for premium-tier users in 2026-Q1?" returns accurate results even if some users have since downgraded. SCD-2 captures this.
- **Cross-fact analytics natural.** Conformed dimensions make joins clean: "of users who searched for yoga, what fraction booked a yoga class within a week?" — single query crossing `fact_search_query` and `fact_booking_lifecycle`.
- **Performance excellent.** ClickHouse is optimised for star-schema queries — denormalised dimensions, columnar storage on facts, sort-merge joins on surrogate keys.
- **Self-service analytics.** Analysts (or dashboards) can answer most business questions from marts without needing to understand the source-system schema.

**Harder:**

- **dbt snapshot complexity.** SCD-2 via snapshots requires care — choosing the right strategy (`check` vs `timestamp`), handling deletes correctly, scheduling snapshots before downstream models. Documented in [ADR-0084](0084-dbt-warehouse-transformations.md).
- **Storage growth from history.** Type 2 dimensions accumulate rows as attributes change. For a high-churn dimension (`dim_user` if attributes change weekly) this can be substantial. Mitigated by ClickHouse compression and by careful selection of which columns to track-for-change.
- **Late-arriving fact handling.** Out-of-order facts referencing past dimension versions require lookups via `valid_from`/`valid_to`, not "current". Most BI tools handle this correctly when the join is expressed correctly; bugs are easy to introduce.
- **Reconciliation must be ongoing.** Without it, warehouse drifts silently from OLTP truth. Reconciliation jobs are not optional.
- **Time-zone correctness needs vigilance.** UTC-vs-local errors are the #1 class of warehouse bug; explicit conventions (`time_sk` UTC always, `event_date_local` for display) help but require code-review discipline.
- **Schema evolution requires planning.** Adding a column to a dimension is easy; changing a fact's grain (e.g. moving from "per state transition" to "per booking") is a full rebuild. Captured via dbt's `--full-refresh` mechanism and Airflow's backfill DAGs.

## Alternatives considered

### Snowflake schema (normalised dimensions)

Dimensions normalised — `dim_location` references `dim_country` references `dim_continent`. Decision rejected because:
- More joins per query → slower
- ClickHouse is not optimised for many small tables; prefers denormalised wide tables
- The normalisation benefit (less storage) is dwarfed by ClickHouse compression

Star (denormalised) is the consensus choice for ClickHouse-style analytical engines.

### Data Vault 2.0

Hub / link / satellite modelling for highly-flexible source integration. Decision rejected because:
- Vault excels at very-large enterprise warehouses with dozens of source systems where source schemas drift independently
- SportLegion has stable internal source systems (per [ADR-0072](0072-database-per-service.md)) — vault complexity is unwarranted
- Querying vault requires more joins than star — performance suffers

Vault is the right tool for "many sources, unstable schemas, regulatory audit trail". Star is the right tool for "few sources, controlled schemas, fast analytical queries".

### One Big Table (OBT) — denormalised wide facts with no dimensions

Every analytical query reads from a single wide table per fact, dimensions inlined. ClickHouse-friendly. Decision rejected because:
- Schema-change blast radius is enormous (column rename in `dim_user` requires rewriting every wide fact table)
- Conformed dimensions become a copy-paste exercise
- Storage cost balloons

OBT is fine for dashboards-only data marts; not for a coherent multi-fact warehouse.

### SCD Type 1 only (overwrite, no history)

Faster, simpler, no historical attribution. Decision rejected because:
- Defeats the purpose of an analytical warehouse — "what was the revenue for premium-tier users in 2026-Q1?" returns wrong answers if users' tier has changed since
- For compliance / financial reporting, historical attribution is mandatory
- The SCD-2 implementation cost in dbt is modest

Type 1 used only for dimensions that are genuinely immutable or where historical drift is meaningless (`dim_sport`, `dim_time`).

### SCD Type 6 (hybrid 1+2+3)

Combines Type 1 overwrite, Type 2 history, and Type 3 column-pair-of-current-vs-previous. Decision rejected — over-engineering for SportLegion's analytical needs. Type 2 captures full history; current-state queries filter by `is_current = true`; previous-state attribution is a join. Type 6's marginal benefit is not justified.

### Use ClickHouse's MaterializedView for facts directly off CDC

Skip the dbt layer; let ClickHouse materialise everything directly. Decision rejected because:
- ClickHouse MVs are powerful but lack dbt's testing, documentation, lineage, version-control
- Schema changes to MVs require manual ALTER + REPLACE rituals; dbt handles this transparently
- Loss of explicit `staging → marts` layering per [ADR-0082](0082-warehouse-data-layers.md)

ClickHouse MVs are excellent inside dbt models (as the materialisation strategy for incremental aggregates) but not as a replacement for dbt.
