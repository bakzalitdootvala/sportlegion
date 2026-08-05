# 0072. Database-per-service in shared Postgres cluster

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one). 2026-04-26 — Amended: PgBouncer placement clarified — sidecar runs **on each Postgres host**, not on application hosts. Application connects via local HAProxy DB-front per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md), which routes to the appropriate Postgres host's PgBouncer.

## Context

The nine-service decomposition in [ADR-0071](0071-service-decomposition-nine-services.md) raises an immediate data-isolation question: do these services share a single Postgres database, share a single Postgres cluster but use separate databases, or each get their own physical Postgres instance?

The original three-service layout in [ADR-0002](0002-service-boundaries.md) sidestepped this by giving each service either its own data store technology (booking → Postgres, bot → Redis-only, AI → Qdrant + object storage) or no database at all. With nine services, several of them need a relational store: payments, notifications, search (alongside Postgres FTS), warehouse metadata (Airflow / dbt internal state), marketing (campaigns, audiences, experiments, attribution), realtime (optionally for connection-registry persistence). Booking already has one. So the question is concrete: how do we lay out their relational stores?

The choices and their failure modes:

1. **Single shared database, separate schemas, separate users** — gives namespace isolation and permission-level isolation, but services share one query-planner cache, one connection-pool ceiling, and one set of `pg_catalog` metadata locks. Accidental cross-schema JOINs become technically possible (and through team turnover, likely). Independent migrations risk locking each other.

2. **Database-per-service in a shared Postgres cluster** — each service has its own database in the same Patroni HA cluster. Connection pools are per-database. Cross-database JOINs are physically impossible without explicit FDW. Per-database backups, per-database connection limits, per-database failover semantics are all available. Operationally, only one Patroni cluster to maintain.

3. **Physical-Postgres-per-service** — total isolation. Each service runs on its own Postgres instance. Maximum blast-radius separation, but operational cost multiplies eightfold for HA configuration, backup pipelines, monitoring, and patching. At the reference deployment's scale this is overkill — the marginal isolation does not justify the marginal operations work.

The benefit of strong data-layer isolation between services is well-documented in microservice literature and is one of the clearer "right answers" in the space. The remaining question is how *much* isolation, traded against operational cost.

## Decision

Each service that needs a relational store gets its **own Postgres database** within the shared Patroni HA cluster from [ADR-0019](0019-postgres-ha-patroni-etcd.md). Each database has its own application-level user, its own connection-pool quota in PgBouncer, and its own Alembic migration tree. Cross-database access is forbidden — services communicate via HTTP per [ADR-0002](0002-service-boundaries.md) or events per [ADR-0078](0078-inter-service-event-taxonomy.md).

### Database inventory

| Database | Owner service | Purpose | Owner user | Replica reader user |
|---|---|---|---|---|
| `sportlegion_booking_db` | sportlegion_booking | Transactional core: users, catalog, sessions, bookings, availability, audit | `booking_app` | `booking_replica_reader` |
| `sportlegion_payments_db` | sportlegion_payments | Payment intents, refunds, subscriptions, webhooks, reconciliation | `payments_app` | `payments_audit_reader` |
| `sportlegion_notifications_db` | sportlegion_notifications | Template registry, delivery state, bounce log, opt-out registry | `notifications_app` | `notifications_audit_reader` |
| `sportlegion_search_db` | sportlegion_search | Search indexes (Postgres FTS), facet caches, search analytics | `search_app` | `search_replica_reader` |
| `sportlegion_warehouse_metadata_db` | sportlegion_warehouse | Airflow metadata DB, dbt run artefacts, lineage records | `warehouse_app` | `warehouse_replica_reader` |
| `sportlegion_marketing_db` | sportlegion_marketing | Campaigns, audience definitions and materialised cohorts, experiments and variant assignments, lifecycle-automation rules, attribution paths, template registry ([ADR-0107](0107-marketing-service-bounded-context.md)) | `marketing_app` | `marketing_replica_reader` |
| `sportlegion_realtime_db` (optional) | sportlegion_realtime | Connection registry only if persistent state proves necessary; Redis-only otherwise | `realtime_app` | n/a |

`sportlegion_bot` and `sportlegion_ai` continue to have no Postgres database per [ADR-0002](0002-service-boundaries.md). Bot uses Redis FSM only. AI uses Qdrant + object storage. ClickHouse for warehouse data lives in its own infrastructure outside this Postgres cluster.

### User-and-permission model

For each application database two principal roles exist:

- **`{service}_app`** — full DDL + DML on its database's `public` schema. Used by the application at runtime and for migrations. Connection limit set per service via `ALTER ROLE ... CONNECTION LIMIT N`.
- **`{service}_replica_reader`** or **`{service}_audit_reader`** — `SELECT` only on its database's `public` schema. Used for analytical reads (warehouse Debezium connectors, audit pipelines, monitoring). Connection limit lower than the app role.

A platform-level role **`platform_dba`** has cluster-wide privileges for backup, restore, and emergency intervention. It is two-person-rule per [ADR-0038](0038-secrets-rotation-policy.md) and never used during normal operation.

No application user has any privilege on any database other than its own — neither `SELECT` nor `CONNECT`. Postgres rejects cross-database connection attempts at the protocol level.

### Migration ownership

Each service runs Alembic in its own repository / module path:

```
sportlegion_booking/alembic/         → sportlegion_booking_db
sportlegion_payments/alembic/        → sportlegion_payments_db
sportlegion_notifications/alembic/   → sportlegion_notifications_db
sportlegion_search/alembic/          → sportlegion_search_db
sportlegion_warehouse/alembic/       → sportlegion_warehouse_metadata_db
sportlegion_marketing/alembic/       → sportlegion_marketing_db
sportlegion_realtime/alembic/        → sportlegion_realtime_db (if/when needed)
```

Migrations are independent — service A's migration does not block service B's deploy. A service that depends on data from another service depends on the *event contract*, not the schema. Each service's CI runs only its own migration suite against its own testcontainer Postgres.

### PgBouncer pool layout

**Placement:** PgBouncer runs as a sidecar **on each Postgres host** (not on application hosts). PgBouncer listens on the WireGuard private address per [ADR-0089](0089-wireguard-mesh-network.md) at port `6432` and proxies to the **local Postgres** on `127.0.0.1:5432`. Each of the three Postgres hosts has its own PgBouncer instance pooling connections only to its local Postgres.

**Why on Postgres-host, not app-host:**

- PgBouncer is closely coupled to its target Postgres — it reads `pg_hba.conf` and Postgres credentials for backend authentication
- Co-location simplifies operational concerns (PgBouncer restart needs no cross-host coordination)
- Single PgBouncer pool per Postgres prevents the "200 app workers each opening 30 server connections" pathology that would occur if PgBouncer were per-app-host

**Application-side connection flow (per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md)):**

1. Application connects to **local HAProxy DB-front** at `localhost:5000` (writes) or `localhost:5001` (reads)
2. HAProxy DB-front polls Patroni REST API on each host to identify the current primary; routes to the appropriate Postgres host's PgBouncer at `10.0.0.X:6432`
3. PgBouncer on that host pools the connection and forwards to its local Postgres on `127.0.0.1:5432`

When Patroni promotes a new primary, HAProxy detects the change via the next REST poll and switches routing. Application sees no change — it always connects to local HAProxy.

The PgBouncer config on each Postgres host defines one pool per (database, user) pair:

| Pool | Mode | Pool size | Reserve pool | Purpose |
|---|---|---|---|---|
| `booking_app@booking_db` | transaction | 30 | 5 | Booking application traffic |
| `payments_app@payments_db` | transaction | 20 | 5 | Payment application traffic |
| `notifications_app@notifications_db` | transaction | 20 | 5 | Notification application traffic |
| `search_app@search_db` | transaction | 30 | 5 | Search service operational traffic (ES is the actual search backend per [ADR-0092](0092-search-engine-elasticsearch-primary.md)) |
| `warehouse_app@warehouse_metadata_db` | session | 10 | 2 | Airflow / dbt — session pooling required for prepared-statement-heavy traffic |
| `realtime_app@realtime_db` | transaction | 15 | 5 | Realtime if/when needed |
| `*_replica_reader@*` | transaction | 10 | 2 | Analytics reads, low-priority |

Pool sizes are starting estimates and will be tuned via `pg_stat_activity` and PgBouncer stats once load patterns are known. Per-database pools mean `payments_app` exhausting its pool cannot starve `booking_app`. The same pool layout exists on **all three Postgres hosts** — the host whose Postgres is currently primary serves writes; replicas serve reads.

### Cross-service data needs

Services that need data from another service get it through the public API:

- `sportlegion_warehouse` consumes CDC events from each application database via Debezium replication slots, **not** by `SELECT` from another database
- `sportlegion_search` consumes domain events from RabbitMQ to keep its own indexes up to date, **not** by reading booking's tables
- `sportlegion_realtime` calls `sportlegion_booking` over HTTP to fetch initial state when a client connects, **not** by `SELECT` directly

The only place where multiple databases live in the same Postgres cluster but never see each other is the cluster itself. Each service is technically and operationally separated.

### Backup strategy

Per-database `pg_dump` scheduled separately, stored under per-service paths in object storage. Restore drills (per [ADR-0017](0017-rabbitmq-event-bus.md) and Phase 17 ROADMAP) include "restore one service's database without disturbing the others" as a documented scenario.

Cluster-wide WAL archiving (WAL-G or pgBackRest) gives point-in-time recovery for the whole cluster atomically. Per-database backup gives selective restore capability for specific services.

## Consequences

**Easier:**

- **Independent migration cadence.** Each service ships its own schema changes on its own deploy schedule. No "let's coordinate this Tuesday" two-team conversations.
- **Connection-pool isolation.** Noisy neighbour is no longer a system-wide threat — at worst it degrades one service's response time, not the entire cluster's.
- **Permission boundary is enforced by Postgres itself.** A developer cannot accidentally write a query that reads another service's data, even if they wanted to. This is defence-in-depth on top of the [ADR-0002](0002-service-boundaries.md) "no privileged back-channel" rule.
- **Cleaner audit-log story.** `pg_stat_activity` shows which user is doing what — directly attributable to the originating service. Pre-existing audit-log middleware in each service is enough; no additional cross-cutting query inspection needed.
- **Selective recovery.** A bug in payments that corrupts payments data does not threaten booking data — restore payments from backup independently.
- **Future migration to physical-instance-per-service is mechanical** — a database can be moved out of the shared cluster to its own physical Postgres without changing application code, only connection strings. This is a valuable optionality.

**Harder:**

- **Multiple connection strings to manage.** Eight `*_DATABASE_URL` env vars instead of one. Mitigated by per-service config and Vault-managed secrets per [ADR-0077](0077-secrets-management-vault.md).
- **No cross-service JOIN ever.** Reports that need data from multiple services cannot use SQL JOIN. They go through the warehouse instead. This is the price of isolation; the warehouse exists precisely to satisfy this need.
- **Slightly higher operational footprint than a single shared DB.** Each database has its own backup schedule, its own WAL slot, its own Alembic suite. Mitigated by uniform tooling — `make migrate-all` runs every service's migrations in dependency-aware order.
- **Test fixtures can't share data.** Each service's integration tests need their own testcontainer Postgres; cross-service end-to-end tests need to coordinate via the public APIs and event bus, not via shared SQL fixtures. This is correct (it tests the *real* boundary) but more work than a shared in-memory test schema.

## Alternatives considered

### Single database, schema-per-service

Already analysed in Context. Decision rejected because:
- Shared connection pool ceiling (noisy neighbour at the cluster level)
- Shared query-planner cache (warehouse-style heavy queries can evict booking's hot plan cache)
- Cross-schema JOINs are technically possible — encourages exactly the kind of subtle coupling [ADR-0002](0002-service-boundaries.md) tries to prevent
- Migration locks on `pg_catalog` can serialise across schemas in pathological cases
- One backup file per cluster, not per service — selective restore is harder

The shared-schema approach saves about 5% of operational complexity at the cost of a meaningful chunk of isolation. Wrong trade-off for this scale.

### Physical Postgres instance per service

Considered as the gold-standard isolation. Decision rejected at this stage because:
- Eight HA Patroni clusters versus one is roughly eight times the operational work — backups, patching, monitoring, restore drills, capacity planning, certificate rotation
- At reference-deployment traffic the actual benefit is modest — the cluster is not the bottleneck; the application logic is
- Database-per-service in a shared cluster preserves the *option* to split out later, when there is a reason — e.g. when one service's load justifies its own hardware

If the system ever sees genuine production scale where one service threatens cluster capacity, that service migrates to its own instance. Until then, shared cluster is the right balance.

### Microservice-per-database with cross-database connection sharing

A pattern where every service has its own database but they share a single PgBouncer pool. Rejected because the whole point of database-per-service is per-database connection isolation; sharing the pool re-introduces noisy neighbour at the pooler level. Per-database PgBouncer pools are not optional.

### Foreign Data Wrapper for cross-database access

Postgres FDW lets one database "read" tables from another via a wrapper. Rejected as a general pattern because:
- It re-introduces the schema-coupling problem [ADR-0002](0002-service-boundaries.md) is designed to prevent — service A becomes a client of service B's table layout
- FDW queries do not benefit from PgBouncer pooling — they hold connections on both sides
- Better tools exist for the legitimate use case (warehouse cross-service reports): Debezium CDC into ClickHouse where star-schema modelling makes cross-service joins natural and cheap

FDW remains available as an emergency tool for one-off operational queries, but is never used as a runtime application pattern.
