# sportlegion_marketing

> Growth-engineering service — campaign orchestration, audience segmentation, A/B experimentation, lifecycle automation, attribution. Ninth service of the platform.

**Language:** English · [Русский](README.ru.md)

## 1. Purpose and bounded context

`sportlegion_marketing` is the **growth-engineering brain** of the platform. It owns campaign decisioning — *what* to send and *to whom* and *when* — and delegates *how* to deliver to `sportlegion_notifications`. It reads from `sportlegion_warehouse` for analytical signals that drive segmentation and attribution. It is the ninth service of the platform, added per [ADR-0107](../docs/adr/0107-marketing-service-bounded-context.md) and reflected in the amended [ADR-0071](../docs/adr/0071-service-decomposition-nine-services.md).

Bounded context covers:

- **Campaign management.** One-off campaigns, recurring lifecycle messages, event-triggered campaigns. CRUD, scheduling, send orchestration, post-campaign metrics.
- **Audience segmentation.** Parameterised SQL queries against ClickHouse marts in `sportlegion_warehouse`; materialised cohorts; periodic refresh; on-demand recomputation.
- **A/B experimentation.** Variant assignment with sticky-by-user persistence; statistical significance computation (`scipy.stats`); multiple-comparison correction (Bonferroni); sequential-testing support.
- **Lifecycle automation.** Declarative rule engine (YAML rules) driven by upstream domain events. Examples: welcome series on `user.registered`, post-booking follow-up on `booking.completed`, re-engagement on inactivity, win-back on `subscription.cancelled`.
- **Attribution.** Acquisition source → first session → conversion → lifetime value path tracking. Multiple attribution models supported (last-touch, first-touch, linear, time-decay) per [ADR-0107](../docs/adr/0107-marketing-service-bounded-context.md).
- **Template library.** Versioned cross-channel templates (email, push, WhatsApp, SMS); rendering coordination delegated to notifications; variant management for experiments.
- **Cross-channel cadence rules.** Declarative chains ("send X via push; if no engagement in 24h, send via email; if no engagement in 48h, send via WhatsApp").
- **Frequency capping.** Per-user max marketing-class messages per period; respects per-user and per-tenant overrides.

Out of scope: actual delivery (`sportlegion_notifications` handles all transports), source-of-truth user/booking/payment data (owned by respective services), AI-generated personalised content (`sportlegion_ai` generates; this service consumes).

## 2. Public surface

### REST API

Versioned under `/api/v1/...`, contract in `docs/openapi/marketing.yaml`:

- `/api/v1/campaigns/...` — CRUD campaigns, schedule, send, analytics
- `/api/v1/audiences/...` — define segments, materialise cohorts, list members
- `/api/v1/experiments/...` — A/B test setup, variant assignment, statistical results
- `/api/v1/automation/...` — lifecycle rule CRUD
- `/api/v1/templates/...` — template library management (delegates render to notifications)
- `/api/v1/attribution/...` — conversion path queries

All endpoints require staff JWT or service JWT (per [ADR-0080](../docs/adr/0080-service-to-service-auth.md)) — end users have no direct interaction with this service.

### Events published

Published to topic exchange `sportlegion.marketing.events`:

- `campaign.scheduled.v1` — new campaign queued for execution
- `campaign.launched.v1` — campaign send batch initiated
- `campaign.completed.v1` — all sends finished; metrics snapshot stored
- `campaign.dispatch.v1` — actual dispatch event consumed by `sportlegion_notifications` for delivery
- `audience.materialised.v1` — segment refreshed; new member count available
- `experiment.variant_assigned.v1` — user assigned to variant (one-off when first encountered)
- `experiment.concluded.v1` — A/B experiment ended; winner declared (or null on no-significance)
- `automation.rule_triggered.v1` — lifecycle rule fired for a user
- `attribution.conversion_attributed.v1` — conversion event recorded with attribution chain

### Events consumed

Subscribes broadly across upstream domains for lifecycle automation triggers:

- From `sportlegion.booking.events`: `user.registered.v1`, `booking.completed.v1`, `booking.no_show.v1`, `tenant.provisioned.v1`
- From `sportlegion.payment.events`: `subscription.activated.v1`, `subscription.cancelled.v1`, `payment.failed.v1`
- From `sportlegion.ai.events`: `ai.recommendation_generated.v1`
- From `sportlegion.warehouse.events`: `warehouse.feature_view_updated.v1` (refreshes audience materialisation)

Consumer group: `marketing-service-workers` on quorum queues with DLX retry per [ADR-0079](../docs/adr/0079-rabbitmq-topology.md).

### Real-time channels

None. Marketing emits events; `sportlegion_realtime` may surface marketing notifications in-app, but the marketing service itself does not maintain WebSocket connections.

## 3. Dependencies

### Internal dependencies

- **Postgres** — owns database `sportlegion_marketing_db` (per [ADR-0072](../docs/adr/0072-database-per-service.md)) for campaigns, audiences (definitions + materialised cohorts), experiments, automation rules, attribution paths, template registry.
- **ClickHouse** (read-only) — analytical marts in `sportlegion_warehouse` per [ADR-0083](../docs/adr/0083-warehouse-star-schema-scd2.md); used for segmentation queries and attribution computation.
- **Redis (host-local)** — cache for materialised audience counts; experiment variant assignment cache (sticky-by-user); rate-limit counters for campaign send rate.
- **Redis (shared)** — distributed locks on campaign launch, rate-limit tokens.
- **RabbitMQ** — publishes marketing events; consumes broad subscription from upstream domains (per [ADR-0079](../docs/adr/0079-rabbitmq-topology.md)).
- **HashiCorp Vault** — credentials for ClickHouse, third-party analytics providers (per [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_notifications`** — delivery delegation via HTTP and `campaign.dispatch.v1` events.
- **`sportlegion_booking`** — synchronous HTTP for user profile, contact-channel resolution, tenant configuration lookup.
- **`sportlegion_warehouse`** — read-only HTTP and ClickHouse access for analytical signals.
- **`sportlegion_ai`** (optional) — content generation for marketing copy variants.

### External dependencies

- **Google Analytics 4** (optional) — acquisition source signals; integration is opt-in per tenant via Vault-stored measurement ID + API secret.
- **Mixpanel** (optional) — product analytics signals; opt-in similarly.

## 4. Configuration

### Environment variables

Prefix `SPORTLEGION_MARKETING_`, loaded via `pydantic-settings`. See [sportlegion_marketing/config.py](config.py) for the typed schema. Required:

- `DATABASE_URL`, `DATABASE_READONLY_URL` — Postgres write/read pools.
- `CLICKHOUSE_URL`, `CLICKHOUSE_USERNAME_REF`, `CLICKHOUSE_PASSWORD_REF` — read-only warehouse access.
- `REDIS_LOCAL_URL`, `REDIS_SHARED_URL` — host-local cache and distributed locks.
- `RABBITMQ_URL` — AMQP DSN.
- `NOTIFICATIONS_SERVICE_URL`, `BOOKING_SERVICE_URL`, `WAREHOUSE_SERVICE_URL` — internal HTTP targets.
- `AUTH_JWT_VERIFICATION_KEY_REF`, `AUTH_SERVICE_JWT_SIGNING_KEY_REF` — Vault references.

### Vault paths

- `secret/sportlegion/marketing/clickhouse/credentials` — ClickHouse read-only service account.
- `secret/sportlegion/marketing/jwt/service-signing` — service-JWT signing key.
- `secret/sportlegion/marketing/ga4/{tenant_id}` — per-tenant GA4 credentials (optional).
- `secret/sportlegion/marketing/mixpanel/{tenant_id}` — per-tenant Mixpanel credentials (optional).
- `database/creds/marketing-rw`, `database/creds/marketing-ro` — dynamic Postgres credentials.

### Feature flags

Read from the central feature-flag store (per [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Marketing-relevant flags include `marketing_lifecycle_automation_enabled`, `marketing_experiments_enabled`, `marketing_attribution_tracking_enabled`, `marketing_audience_materialisation_enabled`, `marketing_external_analytics_sync_enabled`.

## 5. Local development

### Prerequisites

- Python 3.12 with the project's `uv` virtualenv.
- Docker Compose stack: `postgres`, `clickhouse`, `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- Project root `.env` populated from `.env.example`.

### Running the service

```bash
docker compose up -d postgres clickhouse redis rabbitmq vault-dev otel-collector
make migrate svc=marketing
make run svc=marketing
```

The service binds Uvicorn workers to `127.0.0.1:8009`; the Nginx sidecar (per [ADR-0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md)) terminates TLS in production but is bypassed in local dev.

### Running tests

```bash
make test svc=marketing
make test svc=marketing type=e2e
```

End-to-end tests use a real ClickHouse single-node instance for segmentation queries; experiment statistics tests use known sample data with deterministic random seed.

### Migrations

```bash
make migrate svc=marketing
make migrate-rev svc=marketing msg="add experiment table"
make migrate-down svc=marketing
```

Migrations follow the safety policy in [ADR-0007](../docs/adr/0007-migration-safety-policy.md): expand-then-contract, no destructive changes inside a single deploy, RLS-aware.

### Marketing-specific operator commands

```bash
make marketing-audience-materialise audience=<id>     # Materialise an audience cohort
make marketing-experiment-analyse experiment=<id>     # Compute experiment statistics
make marketing-attribution-rebuild window=30d         # Rebuild attribution paths
```

## 6. SLOs and SLAs

`sportlegion_marketing` is a **Tier 2** service (degradation does not block transactional flows; campaigns deferred-not-lost). Targets per [docs/quality-targets.md](../docs/quality-targets.md):

- Availability: **99.9%** (≤8.7 hours downtime per year).
- Campaign-API latency p95: **≤500 ms** for CRUD endpoints.
- Audience materialisation latency p95: **≤5 minutes** for cohorts < 100k members.
- Lifecycle rule firing latency p95: **≤30 seconds** from event arrival to dispatch event published.
- RTO: **≤2 minutes**.
- RPO: **≤5 minutes** for campaign metadata; in-flight campaign state may need replay.

## 7. Cross-references

### Related ADRs

Marketing domain: [0107](../docs/adr/0107-marketing-service-bounded-context.md), [0108](../docs/adr/0108-per-region-pricing-policy.md), [0109](../docs/adr/0109-global-sport-catalog.md).

Service decomposition: [0001](../docs/adr/0001-record-architecture-decisions.md), [0002](../docs/adr/0002-service-boundaries.md), [0071](../docs/adr/0071-service-decomposition-nine-services.md), [0072](../docs/adr/0072-database-per-service.md).

Compliance and consent: [0021](../docs/adr/0021-compliance-posture.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0095](../docs/adr/0095-trai-dlt-sms-msg91.md), [0097](../docs/adr/0097-universal-18-plus-age-gate.md), [0098](../docs/adr/0098-dpdp-act-compliance-posture.md), [0100](../docs/adr/0100-pii-redaction-presidio.md), [0104](../docs/adr/0104-timezone-handling-invariant.md).

Platform and infrastructure: [0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0103](../docs/adr/0103-symmetric-warehouse-distribution.md).

Inter-service contracts: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

Cross-service interaction: [0083](../docs/adr/0083-warehouse-star-schema-scd2.md) (warehouse marts read), [0093](../docs/adr/0093-india-payment-providers.md) (payment events consumed), [0094](../docs/adr/0094-whatsapp-business-api-bsp.md) (WhatsApp delivery), [0096](../docs/adr/0096-push-notification-fallback.md) (cross-channel cadence), [0106](../docs/adr/0106-membership-freeze-pause.md) (pause-aware lifecycle rules).

### System documentation

- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — runtime topology and service map.
- [docs/DESIGN.md](../docs/DESIGN.md) — domain model, invariants, data flows.
- [docs/ROADMAP.md](../docs/ROADMAP.md) — phased delivery plan.
- [docs/quality-targets.md](../docs/quality-targets.md) — SLO / SLI / SLA catalogue.
- [docs/marketing/](../docs/marketing/) — strategic marketing docs (channel matrix, GTM playbook, brand guidelines).
- [docs/adr/](../docs/adr/) — full ADR index.
