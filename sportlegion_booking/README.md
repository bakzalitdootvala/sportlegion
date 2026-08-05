# sportlegion_booking

> Transactional core of the platform — owns the booking state machine, catalog, users, organisations, and authentication.

**Language:** English · [Русский](README.ru.md)

## 1. Purpose and bounded context

`sportlegion_booking` is the **transactional system of record** for the platform. It owns the lifecycle of every reservation across the network — drop-in sessions, group-class registrations, and self-led resource holds (courts, lanes, racks, machines, halls). It is the only service permitted to write to the booking, session, class, resource, user, and tenant tables.

Bounded context covers:

- **Booking lifecycle.** State machine `requested → confirmed → completed | cancelled | no_show` with conflict-free guarantees enforced by PostgreSQL `EXCLUDE USING gist` constraints, not application code (see [ADR-0004](../docs/adr/0004-booking-conflict-detection.md)).
- **Catalog ownership.** Sessions, classes, resources, programmes, and pricing live here as the source of truth; `sportlegion_search` consumes a denormalised projection via CDC.
- **Identity and authentication.** JWT issuance, refresh-token rotation, refresh-token blocklist, password hashing (Argon2id), per-tenant user directory.
- **Multi-tenancy primitives.** `tenant_id` on every business row, Postgres Row-Level Security policies, tenant provisioning workflow.
- **Audit trail.** Append-only audit log distinct from the interaction log used by `sportlegion_ai` and `sportlegion_bot`.

Out of scope: payment processing (`sportlegion_payments`), notification fan-out (`sportlegion_notifications`), catalog search and admin global search (`sportlegion_search`), real-time push (`sportlegion_realtime`), AI-assisted recommendations (`sportlegion_ai`), analytical aggregations (`sportlegion_warehouse`).

## 2. Public surface

### REST API

Versioned under `/api/v1/...`, contract defined in `docs/openapi/booking.yaml` (per [ADR-0070](../docs/adr/0070-inter-service-contracts-openapi.md)). Primary resources:

- `/api/v1/auth/...` — login, refresh, logout, password reset, MFA enrolment.
- `/api/v1/tenants/...` — tenant provisioning, domain attachment, settings.
- `/api/v1/users/...` — user CRUD, profile, RBAC role assignment.
- `/api/v1/sessions/...` — session schedule, search, availability, drop-in booking.
- `/api/v1/classes/...` — group classes, instructor assignment, registrations, waitlist.
- `/api/v1/resources/...` — resource catalogue (courts, lanes, racks), self-led holds.
- `/api/v1/bookings/...` — booking CRUD, cancellation, status transitions.

All endpoints require either a user JWT or a service JWT (per [ADR-0080](../docs/adr/0080-service-to-service-auth.md)) and resolve `tenant_id` from the token claim before any database query — RLS enforces isolation as a backstop.

### Events published

Published to topic exchange `sportlegion.booking.events` with structured routing keys per [ADR-0078](../docs/adr/0078-inter-service-event-taxonomy.md):

- `booking.requested.v1` — hold created, awaits payment.
- `booking.confirmed.v1` — payment received, slot locked.
- `booking.cancelled.v1` — by user, staff, or auto-expiry.
- `booking.completed.v1` — post-attendance settlement.
- `booking.no_show.v1` — attendance window expired without check-in.
- `session.scheduled.v1`, `session.cancelled.v1`, `session.rescheduled.v1`.
- `class.scheduled.v1`, `class.cancelled.v1`, `class.capacity_changed.v1`.
- `user.registered.v1`, `user.profile_updated.v1`, `user.deleted.v1`.
- `tenant.provisioned.v1`, `tenant.suspended.v1`.

Schema registry per [ADR-0078](../docs/adr/0078-inter-service-event-taxonomy.md); breaking changes require a new major version on the routing key.

### Events consumed

Subscribed to topic exchanges of upstream domains:

- From `sportlegion.payment.events`: `payment.completed.v1` (transitions booking to confirmed), `payment.failed.v1` (releases hold), `payment.refunded.v1` (transitions booking to cancelled).
- From `sportlegion.ai.events`: `ai.recommendation_accepted.v1` (drives auto-booking flow when the user opts in).

Consumer group: `booking-service-workers` on quorum queues with DLX retry per [ADR-0079](../docs/adr/0079-rabbitmq-topology.md).

### Real-time channels

None directly. `sportlegion_booking` does not maintain WebSocket connections; live availability and live class rosters are derived from the event stream by `sportlegion_realtime`.

## 3. Dependencies

### Internal dependencies

- **Postgres** — owns database `sportlegion_booking_db` in the shared Patroni HA cluster (per [ADR-0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [ADR-0072](../docs/adr/0072-database-per-service.md)). Reaches the cluster through the local HAProxy DB-front; the PgBouncer pool is co-located on each Postgres host.
- **Redis (host-local)** — caches read-heavy availability projections and the RAG-shared cache (per [ADR-0031](../docs/adr/0031-active-active-application-deployment.md)).
- **Redis (shared)** — refresh-token blocklist, FSM state for multi-step flows, distributed rate limit.
- **RabbitMQ** — publishes booking events (through the transactional outbox relay) and consumes payment/AI events on the single cluster spanning all three hosts (per [ADR-0017](../docs/adr/0017-rabbitmq-event-bus.md), [ADR-0079](../docs/adr/0079-rabbitmq-topology.md)).
- **Object storage (MinIO/S3)** — waivers, certificates, profile photos (per [ADR-0045](../docs/adr/0045-object-storage-minio.md)).
- **HashiCorp Vault** — secrets and dynamic Postgres credentials (per [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **OpenTelemetry Collector** — traces, metrics, logs (per [ADR-0018](../docs/adr/0018-opentelemetry-collector.md)).

### External dependencies

None directly. Payment provider calls go through `sportlegion_payments`; messenger delivery goes through `sportlegion_notifications` and `sportlegion_bot`.

## 4. Configuration

### Environment variables

Prefix `SPORTLEGION_BOOKING_`, loaded via `pydantic-settings` from the environment then `.env` (local dev only). See [sportlegion_booking/config.py](config.py) for the typed schema. Required:

- `DATABASE_URL`, `DATABASE_READONLY_URL` — Postgres write/read pools via local HAProxy.
- `REDIS_LOCAL_URL`, `REDIS_SHARED_URL` — host-local and cross-origin Redis.
- `RABBITMQ_URL` — AMQP DSN to the host-local RabbitMQ node.
- `AUTH_JWT_SIGNING_KEY_REF`, `AUTH_JWT_VERIFICATION_KEY_REF` — Vault references, never the key material itself.
- `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_ACCESS_KEY_REF`, `OBJECT_STORAGE_SECRET_KEY_REF` — MinIO/S3 access.

### Vault paths

- `secret/sportlegion/booking/jwt/signing` — current and overlap-window signing keys.
- `secret/sportlegion/booking/object-storage` — MinIO access key pair.
- `database/creds/booking-rw`, `database/creds/booking-ro` — dynamic Postgres credentials issued by the Vault Database secret engine.

### Feature flags

Read from the central feature-flag store (per [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Booking-relevant flags include `booking_v2_state_machine`, `waitlist_enabled`, `class_capacity_overbooking`, `auto_recommendation_booking`. Full inventory in [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md).

## 5. Local development

### Prerequisites

- Python 3.12 with the project's `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `minio`, `vault-dev`, `otel-collector`.
- Project root `.env` populated from `.env.example`.

### Running the service

```bash
docker compose up -d postgres redis rabbitmq minio vault-dev otel-collector
make migrate svc=booking
make run svc=booking
```

The service binds Uvicorn workers to `127.0.0.1:8001`; the Nginx sidecar (per [ADR-0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md)) terminates TLS in production but is bypassed in local dev.

### Running tests

```bash
make test svc=booking
make test svc=booking type=e2e
```

Tests assume a real Postgres — no SQLite, no mocked DB — per project convention.

### Migrations

```bash
make migrate svc=booking
make migrate-rev svc=booking msg="add foo"
make migrate-down svc=booking
```

Migrations follow the safety policy in [ADR-0007](../docs/adr/0007-migration-safety-policy.md): expand-then-contract, no destructive changes inside a single deploy, RLS-aware.

## 6. SLOs and SLAs

`sportlegion_booking` is a **Tier 1** service. Targets per [docs/quality-targets.md](../docs/quality-targets.md):

- Availability: **99.99%** (≤52 minutes downtime per year).
- Latency p50/p95/p99: **30 ms / 80 ms / 200 ms** for read paths; **80 ms / 200 ms / 500 ms** for write paths.
- RTO: **≤30 seconds** (Patroni failover).
- RPO: **0** (synchronous replication, fail-closed on dual-loss per [ADR-0088](../docs/adr/0088-synchronous-replication-postgres.md)).
- Error budget: **0.01%** monthly; burn-rate alerts at 1 h / 6 h windows per [ADR-0032](../docs/adr/0032-slo-and-error-budget-policy.md).

## 7. Cross-references

### Related ADRs

Booking domain: [0001](../docs/adr/0001-record-architecture-decisions.md), [0002](../docs/adr/0002-service-boundaries.md), [0003](../docs/adr/0003-timestamp-range-slot-model.md), [0004](../docs/adr/0004-booking-conflict-detection.md), [0005](../docs/adr/0005-idempotency-via-sha256-keys.md), [0008](../docs/adr/0008-timing-and-ttl-constants.md), [0009](../docs/adr/0009-pricing-model.md), [0061](../docs/adr/0061-sport-catalog.md), [0062](../docs/adr/0062-session-formats.md), [0066](../docs/adr/0066-class-capacity-waitlist-skill-levels.md), [0067](../docs/adr/0067-equipment-and-resource-booking.md).

Multi-tenancy and security: [0014](../docs/adr/0014-auth-jwt-rotation.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0074](../docs/adr/0074-soft-delete-pattern.md), [0075](../docs/adr/0075-row-level-security.md).

Platform and infrastructure: [0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [0020](../docs/adr/0020-uuid-v7-primary-keys.md), [0031](../docs/adr/0031-active-active-application-deployment.md), [0072](../docs/adr/0072-database-per-service.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0088](../docs/adr/0088-synchronous-replication-postgres.md).

Inter-service contracts: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### System documentation

- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — runtime topology and service map.
- [docs/DESIGN.md](../docs/DESIGN.md) — domain model, invariants, data flows.
- [docs/ROADMAP.md](../docs/ROADMAP.md) — phased delivery plan.
- [docs/quality-targets.md](../docs/quality-targets.md) — SLO / SLI / SLA catalogue.
- [docs/adr/](../docs/adr/) — full ADR index.
