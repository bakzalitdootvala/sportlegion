# 0035. Analytics boundary and CDC strategy

- **Status:** Proposed
- **Date:** 2026-04-17
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-17 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[DESIGN.md §Evolution](../DESIGN.md) notes that *"FX conversion... is a reporting concern, isolated in a future DWH"* and that analytics is explicitly deferred. [ADR-0011](0011-interaction-log-vs-audit-log.md) draws a similar line: interaction-log and audit-log tables are for **point-in-time lookup, not dashboards**; analytics aggregations happen downstream.

What neither of those ADRs answers is *how*. Where does the OLTP system end and the analytics system begin? Which direction does data flow? What is the schema shape on the OLAP side? What are the PII obligations at the boundary?

Getting this right matters now, even before implementation:

- The OLTP schema ([DESIGN.md](../DESIGN.md) domain model) must carry the fields analytics needs without polluting itself with reporting concerns.
- The boundary defines PII obligations ([ADR-0021](0021-compliance-posture.md)); getting it wrong produces compliance debt.
- Product metrics ([ADR-0033](0033-cost-model-methodology.md) unit economics, conversion rate, retention) need a source that doesn't hammer OLTP.

## Decision

### The boundary: CDC from Postgres to a separate analytics store

OLTP and OLAP live in separate stores. No direct queries from dashboards or ML jobs against the booking database. Data flows one-way: OLTP → CDC → warehouse. The warehouse is read-only for analytics consumers.

**Change data capture** via **Debezium** reading Postgres logical replication. Debezium emits change events (INSERT / UPDATE / DELETE) to RabbitMQ topics following the existing event-bus conventions ([ADR-0017](0017-rabbitmq-event-bus.md)) — one topic per source table, routing key `cdc.<schema>.<table>.<op>`.

The analytics store is **ClickHouse**, self-hosted. ClickHouse consumes CDC events through a Kafka-compatible ingestion layer (RabbitMQ has a stream plugin that speaks the wire protocol close enough for ClickHouse's `Kafka` table engine, which is the mechanism we'll lean on).

### Topology

```
┌────────────┐                ┌─────────────┐              ┌─────────────┐
│ PostgreSQL │──logical rep──▶│   Debezium  │──CDC events─▶│  RabbitMQ   │
│  primary   │                │  connector  │              │ (cdc.* keys)│
└────────────┘                └─────────────┘              └──────┬──────┘
                                                                  │
                                                                  ▼
                                                           ┌─────────────┐
                                                           │ ClickHouse  │
                                                           │ (star-schema│
                                                           │  fact+dim)  │
                                                           └──────┬──────┘
                                                                  │
                                                                  ▼
                                                           ┌─────────────┐
                                                           │  Grafana /  │
                                                           │  Metabase / │
                                                           │  ad-hoc SQL │
                                                           └─────────────┘
```

Debezium runs as a sidecar next to Postgres primary; its publication tracks only the tables explicitly enumerated in `ops/cdc/publications.sql`. Admin tables, secrets tables, and the `audit_logs` table are not in the publication — audit shipping is a separate concern (same mechanism, different topic + more restrictive consumers).

### Schema shape at the warehouse

Star schema, not 3NF. ClickHouse is columnar and join-expensive on large scale; the conventional shape is denormalised fact tables with dimension tables for slowly-changing attributes.

Representative fact tables for MVP-era analytics:

- `fact_booking_lifecycle` — one row per booking state transition, with timestamps, `user_id`, `trainer_id`, `location_id`, `service_id`, `price_total`, `currency`, `status_before`, `status_after`, `trace_id`. Addresses funnel questions.
- `fact_payment` — one row per payment-state transition.
- `fact_ai_query` — one row per user AI interaction: intent, chosen provider/model, token counts, cached/uncached split, cost, latency, grounding confidence, safety verdict. Powers AI-quality and AI-cost dashboards.
- `fact_tool_call` — one row per AI tool invocation ([ADR-0026](0026-tool-calling-scope-and-injection-defense.md)), with tool name, outcome, latency.

Dimension tables for stable entities: `dim_location`, `dim_master`, `dim_service`, `dim_user_cohort` (bucketed; the individual user is not itself a dimension for privacy reasons — see below).

### Privacy obligations at the boundary

The warehouse is where PII obligations get interesting. A booking fact needs a user identifier for cohort analysis but must not carry raw email / phone / full name — a compromised warehouse would otherwise be a PII disclosure incident without a transactional precedent.

Rules at the CDC boundary:

- **Pseudonymisation, not anonymisation.** `user_id` is replaced by a `user_pseudonym` derived by HMAC-SHA256 with a warehouse-only secret. The pseudonym is stable across time (so cohort analysis works) and reversible only by a holder of the secret (for legal-obligation audit, not for day-to-day analytics).
- **PII columns never leave Postgres.** Email, phone, full name, date of birth, government-ID fields — all filtered out in the Debezium column-mask configuration. If analytics ever needs them, it opens a conversation about the specific use case, not a pipeline change.
- **Deletion right propagates.** When [ADR-0021](0021-compliance-posture.md)'s `DELETE /v1/me` cascades, a tombstone event goes through CDC; the warehouse replaces the user's rows with the pseudonym-retained, PII-null shape. Full data remains in the tombstone audit log for the statutory retention window per [ADR-0011](0011-interaction-log-vs-audit-log.md).
- **Cross-border transfer considerations.** The warehouse lives in the same region as the OLTP primary (EU); data residency is not a sudden concern at the boundary. Regional sharding (Phase B) would make this decision more interesting; the current decision assumes single-region warehouse.

### Retention

- OLTP: as per [DESIGN.md](../DESIGN.md) — `bookings` kept for accounting horizons (years), `interactions` 90 days, `audit_logs` 2 years.
- Warehouse: fact tables retained **longer** than OLTP where business value exists (booking history for cohort analysis spans years), **shorter** where privacy favours it (AI query events retained 12 months then aggregated and the per-event rows purged).
- Retention policies live in ClickHouse TTL clauses per table, reviewed annually.

### Ingestion cadence and freshness

CDC is near-real-time: expected lag under 10 seconds end-to-end from OLTP commit to warehouse visibility. Dashboards tolerant of this lag (conversion funnels, daily revenue) use the warehouse directly; dashboards needing sub-second freshness (operational monitoring) stay on Prometheus / Grafana over OLTP metrics.

### Business metrics (initial)

Metric catalogue in `docs/analytics/metrics.md` (to be seeded alongside implementation). Non-exhaustive first pass:

- **Booking conversion funnel.** `DRAFT → HOLD → CONFIRMED`, split by location, trainer, service category.
- **AI answer quality.** Grounding-confidence distribution, disclaimer-append rate ([ADR-0029](0029-ai-security-posture.md) T9), user follow-up rate as proxy for satisfaction.
- **Cost per booking / per AI query.** From [ADR-0033](0033-cost-model-methodology.md) cost model, joined to fact tables.
- **Trainer utilisation.** Fraction of working-hours that converted to confirmed bookings, per trainer per month.
- **Per-location revenue.** Straightforward sum by location, split by service category.
- **AI routing effectiveness.** Cost per answer by intent, validating the [ADR-0024](0024-multi-provider-chat-model-router.md) decision matrix.

### Artefacts

- `docs/analytics/README.md` — this boundary decision in reader-friendly terms, plus the metric catalogue.
- `docs/analytics/schema.md` — fact + dimension table schemas.
- `ops/cdc/` — Debezium connector configuration, publication DDL.
- `ops/clickhouse/ddl/` — warehouse DDL.

## Consequences

**Easier:**

- OLTP remains lean: reports don't hit the booking database.
- Analytics queries scale with the warehouse, not the booking system.
- PII obligations have a clean boundary at the pipeline, not diffused across applications.
- Business metrics are first-class; conversion funnels and cost-per-booking have a canonical source.

**Harder:**

- One more stateful system to operate (ClickHouse) plus one more stream processor (Debezium).
- CDC configuration is a real specialty; Debezium + Postgres logical replication has known operational hazards (replication slot management, restart position handling).
- Schema drift between OLTP and warehouse must be managed — add a column in Postgres, the warehouse schema is not automatically aware.
- Pseudonymisation key is a high-value secret; its rotation procedure and compromise plan are non-trivial.

## Alternatives considered

### Read replica for analytics

Simpler: point dashboards at the Postgres replica. Works for small volumes; fails once analytic queries become table scans on multi-million-row fact tables and start stealing CPU from the OLTP replica. Also conflates "analytics" with "OLTP replica" schema, losing the star-schema clarity.

### ETL batch jobs instead of CDC

Nightly pg_dump → ClickHouse. Lower operational complexity. Freshness becomes 24 hours, not 10 seconds, ruling out the class of dashboards that measure operational trends. Accepted as a reasonable starting point if CDC proves operationally painful early on — the warehouse schema would be the same.

### Cloud data warehouse (BigQuery, Snowflake, Redshift)

Beautiful for a commercial deployment, adds vendor dependency and recurring cost the self-hosted ClickHouse avoids. The CDC pipeline is unchanged — Debezium speaks to many sinks. Flipping warehouses is a config change.

### Event-sourcing the entire system (no OLTP tables, CQRS over events)

Cleaner theoretical shape, ten times the implementation effort, ten times the conceptual overhead on every team member. Wrong answer for a system that is not in the event-sourcing sweet spot (highly temporal audits, multi-aggregate invariants).

### Send events directly from the application to the warehouse

Skips Debezium. Doesn't give you "every change ever made to `bookings`" — only the changes the application remembered to emit. CDC from the database is the guarantee; application events are a complement, not a substitute.
