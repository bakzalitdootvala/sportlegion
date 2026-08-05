# Analytics

> Companion to [ADR-0035](../adr/0035-analytics-boundary-cdc.md). The *why* of the OLTP/OLAP split is in the ADR; this document is a reader-friendly map of what data is where, how it gets there, and what questions it answers.

## Overview

Two stores, two purposes.

- **PostgreSQL (OLTP)** — the source of truth. Every booking, payment, user, document lives here. Transactions and invariants live here. Dashboards *do not* query this.
- **ClickHouse (warehouse)** — denormalised, columnar, query-optimised. Every analytical report, every dashboard, every cohort study queries this. CDC from Postgres keeps it near-real-time fresh (target lag < 10 seconds).

Data flows **one way**: Postgres → Debezium → RabbitMQ (`cdc.*` topics) → ClickHouse. There is no application-level double-write. There is no reverse flow from warehouse to OLTP.

PII is **stripped or pseudonymised at the boundary**. The warehouse does not hold email, phone, full name, or similar direct identifiers. A stable HMAC-SHA256 pseudonym per user is carried forward for cohort analysis; the HMAC secret is rotated and held separately from the warehouse itself.

## Fact and dimension tables

Star schema. Fact tables are immutable append-only; dimension tables evolve using ClickHouse's `ReplacingMergeTree` for slowly-changing attributes.

### Facts (grain: one row per event)

| Table | Grain | Source | Used by |
| --- | --- | --- | --- |
| `fact_booking_lifecycle` | One row per booking state transition | `bookings` CDC + audit | Conversion funnel, booking revenue, no-show rate |
| `fact_payment` | One row per payment state transition | `payments` CDC | Payment success rate, provider performance |
| `fact_ai_query` | One row per user AI question | `sportlegion_ai` emits to RabbitMQ directly (not CDC) | AI answer quality, cost per query, intent mix |
| `fact_tool_call` | One row per tool invocation | `sportlegion_ai` event | Tool usage patterns, tool latency, tool error rate |
| `fact_availability_query` | One row per `/v1/availability/slots` hit | application event | Slot demand shape, trainer utilisation |
| `fact_subscription_lifecycle` | One row per subscription state transition | `membership` CDC + Stripe webhook | MRR, churn, plan-mix, dunning recovery rate |
| `fact_class_capacity` | One row per `class_instance` close | `class_instance` CDC | Fill rate per class, waitlist conversion, no-show by class type |
| `fact_wearable_activity` | One row per imported wearable activity | `sportlegion_booking` event | Activity volume, sport-mix per cohort, recovery-band correlations |
| `fact_workout_session` | One row per completed `scheduled_session` | `sportlegion_booking` event | Program completion, training load, PR events |

### Dimensions

| Table | Notes |
| --- | --- |
| `dim_location` | Facility metadata; slowly changing. SCD Type 2 (history preserved via `valid_from` / `valid_to`) |
| `dim_trainer` | Trainer metadata; SCD Type 2 |
| `dim_service` | Catalogue entry; SCD Type 2 |
| `dim_sport` | Sport-catalog entry per ADR-0061 (family, olympic_status, medical_attention_tier); SCD Type 2 |
| `dim_membership_plan` | Plan metadata (visit_mode, location_scope, billing_period); SCD Type 2 |
| `dim_user_cohort` | Cohort bucket (signup month, country, locale). No individual-user dimension by design. |
| `dim_time` | Calendar dimension for date-based rollups |

## Metrics catalogue

First-pass business metrics. Seeded here; expanded as implementation matures.

### Product metrics

- **Booking conversion funnel.** `DRAFT → HOLD → CONFIRMED` transitions, with drop-off rate at each step. Sliced by location, sport family, format (group / personal / mini-group / pair / self_led), user cohort.
- **Booking completion rate.** `CONFIRMED → COMPLETED` vs `CONFIRMED → NO_SHOW`. Sliced by trainer, hour-of-day, service.
- **Class fill rate.** `confirmed_count / capacity_max` at class-start. Persistent < 30% suggests demotion candidate; persistent > 80% suggests promotion or capacity expansion.
- **Waitlist promotion conversion.** `waitlist_promoted → confirmed` rate. Late-cancellation revenue recovery signal.
- **Time-to-confirm distribution.** From `HOLD.created_at` to `CONFIRMED.created_at`. Tail latency here points to payment-provider friction.
- **Trainer utilisation.** `sum(booking_hours) / sum(working_hours)` per trainer per month.
- **Resource utilisation.** `booked_minutes / available_minutes` per resource per day. Surfaces under- and over-utilised assets per ADR-0067.
- **Per-location revenue.** `sum(price_total) where status = COMPLETED` per location per month, in `location.currency`. Split by visit-mode (drop-in vs membership-covered).
- **MRR / yearly revenue.** Sum of active monthly + amortised yearly memberships per ADR-0068.
- **Membership churn.** `cancelled / active_at_period_start` per plan per month.

### AI metrics

- **Intent distribution.** Count per intent category per week. Drift here is a product signal.
- **Grounding-confidence distribution.** Per intent. A falling mean on `contraindications` is a corpus quality alert.
- **Disclaimer-append rate.** Per intent (expected high on `contraindications`, near-zero on `service_info`). Sharp shifts are investigation signals per [ADR-0029 T9](../adr/0029-ai-security-posture.md).
- **Cost per answer.** Input tokens, output tokens, cached tokens, USD. Sliced by provider, model, intent. Validates [ADR-0024](../adr/0024-multi-provider-chat-model-router.md) routing.
- **Tool-call error rate.** Per tool, per outcome type.

### Reliability metrics (warehouse side)

Not all reliability lives in Prometheus; some lives in warehouse-long memory:

- **Monthly SLO achievement** per [ADR-0032](../adr/0032-slo-and-error-budget-policy.md). Monthly aggregate of Prometheus data, joined with deploy calendar.
- **Post-incident follow-up completion rate.** Action items from post-mortems tagged in an `incident_action_items` dimension, measured for completion within SLA.

## Query access patterns

Analytics users (eventually: ourselves, future product/ops team) access the warehouse three ways:

- **Grafana panels** for dashboards — standing queries, SLO dashboards, cost dashboards.
- **Metabase / Superset** for ad-hoc exploration — once a BI tool is provisioned.
- **ClickHouse SQL directly** for one-off deep dives — gated by read-only credentials, separate from the ingestion credentials.

All three hit the warehouse, never OLTP.

## Retention

Per-table TTL. Fact tables retained longer than their OLTP source where business value exists (historical booking analytics) and shorter where privacy dictates (AI query per-event retained 12 months, then aggregated and per-event rows expire).

Retention TTL is declared in DDL per table in `ops/clickhouse/ddl/`. Reviews annually.

## Related

- [ADR-0035](../adr/0035-analytics-boundary-cdc.md) — the boundary decision, CDC mechanism, pseudonymisation rules.
- [ADR-0011](../adr/0011-interaction-log-vs-audit-log.md) — OLTP side of the interaction/audit separation.
- [ADR-0021](../adr/0021-compliance-posture.md) — privacy-by-design scaffolding that constrains what PII leaves OLTP.
- [ADR-0033](../adr/0033-cost-model-methodology.md) — cost data source joined with warehouse facts for cost-per-booking.
