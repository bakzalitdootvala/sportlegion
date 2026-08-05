# sportlegion_realtime

> Live push surface — WebSocket / SSE for live availability, live class rosters, live admin dashboards.

**Language:** English · [Русский](README.ru.md)

## 1. Purpose and bounded context

`sportlegion_realtime` is the **live push surface** of the platform. It maintains long-lived WebSocket and Server-Sent Event connections to clients (web, mobile, admin dashboards) and pushes events from the platform's internal event stream as they happen, with sub-second end-to-end latency.

Bounded context covers:

- **Live availability.** As a slot is held / freed by `sportlegion_booking`, every connected client viewing that resource sees the count update without polling.
- **Live class rosters.** During check-in windows, instructors see attendees flip from `registered` to `checked_in` instantly.
- **Live admin dashboards.** Operations staff see KPIs (current bookings, revenue today, class fill rates) updating in real time without page refresh.
- **Live AI streaming.** SSE forwarding of token streams from `sportlegion_ai` for chat surfaces that don't talk directly to the AI service.
- **Connection management.** Per-tenant connection scoping, JWT-based auth on connect, heartbeats, idle disconnection, sticky-session-friendly horizontal scale.

Out of scope: business logic (sourced entirely from upstream events), persistence (Redis is best-effort working memory; nothing here is the source of truth), outbound push to mobile (`sportlegion_notifications` owns push provider integrations).

## 2. Public surface

### REST API

Minimal — only auxiliary endpoints, contract in `docs/openapi/realtime.yaml`:

- `/api/v1/realtime/health` — readiness and liveness for load balancers.
- `/api/v1/realtime/connections/{tenant_id}/count` — operator visibility into connection counts (staff JWT required).

### Events published

Published to topic exchange `sportlegion.realtime.events`:

- `realtime.connection_opened.v1` — for analytics; sampled, not 1:1.
- `realtime.connection_closed.v1` — for analytics; sampled.
- `realtime.delivery_lag_breached.v1` — operator alert when push latency exceeds SLO.

### Events consumed

Subscribes broadly to event streams of every upstream service to fan out to connected clients:

- From `sportlegion.booking.events`: `booking.requested.v1`, `booking.confirmed.v1`, `booking.cancelled.v1`, `class.capacity_changed.v1`, `session.rescheduled.v1`.
- From `sportlegion.payment.events`: `payment.completed.v1` (drives "payment received" toast on booking flow).
- From `sportlegion.ai.events`: `ai.recommendation_generated.v1` (proactive recommendations surfaced live).
- From `sportlegion.warehouse.events`: `warehouse.feature_view_updated.v1` (refreshes admin dashboard counters).

The realtime service does **not** persist these events; it routes them by `(tenant_id, channel, subscription_filter)` to currently connected sockets and discards them after delivery.

### Real-time channels

The service's primary public surface:

- **WebSocket** at `wss://realtime.<region>.sportlegion.com/ws` — bidirectional channel with subprotocol-negotiated message envelope.
- **Server-Sent Events** at `https://realtime.<region>.sportlegion.com/sse/{channel}` — server-push only; used where WS is unavailable or overkill.

Connect-time auth: JWT in `Sec-WebSocket-Protocol` header (or `Authorization` query string for SSE), `tenant_id` resolved from the token claim. Channel subscription messages reference logical channels (e.g. `availability:resource:{resource_id}`, `class:roster:{class_id}`, `admin:kpi:bookings`).

## 3. Dependencies

### Internal dependencies

- **Redis (shared)** — connection registry (which connection ID is on which host, subscription set per connection), pub/sub fan-out across realtime-service instances.
- **RabbitMQ** — consumes events from every upstream domain.
- **HashiCorp Vault** — JWT verification key (read-only), TLS material (per [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — synchronous HTTP for JWT verification fallback and tenant validation on connect (cached aggressively).

### External dependencies

None. Browser / mobile clients connect directly via the edge (Cloudflare → Nginx sidecar → realtime worker process).

## 4. Configuration

### Environment variables

Prefix `SPORTLEGION_REALTIME_`, see [sportlegion_realtime/config.py](config.py) for the typed schema. Required:

- `REDIS_SHARED_URL` — connection registry and pub/sub.
- `RABBITMQ_URL` — AMQP DSN.
- `BOOKING_SERVICE_URL` — internal HTTP target for tenant validation.
- `AUTH_JWT_VERIFICATION_KEY_REF` — Vault reference (mirror of booking service's verification key set).
- `WS_MAX_CONNECTIONS_PER_WORKER` — per-process socket budget (default tuned to 10 000 per worker).
- `WS_HEARTBEAT_INTERVAL_SECONDS`, `WS_IDLE_TIMEOUT_SECONDS` — keepalive tuning.

The service does **not** own a Postgres database — there is no relational state.

### Vault paths

- `secret/sportlegion/realtime/jwt/verification` — JWT verification key set (current + overlap window).
- `secret/sportlegion/realtime/tls` — TLS material if terminating TLS at the worker (in production it is terminated by the Nginx sidecar).
- No dynamic Postgres credentials — the realtime service has no database.

### Feature flags

Read from the central feature-flag store (per [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Realtime-relevant flags include `live_availability_enabled`, `live_class_roster_enabled`, `live_admin_dashboard_enabled`, `ai_token_streaming_enabled`, `sse_fallback_enabled`.

## 5. Local development

### Prerequisites

- Python 3.12 with the project's `uv` virtualenv.
- Docker Compose stack: `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- `wscat` or browser DevTools for manual WebSocket inspection.

### Running the service

```bash
docker compose up -d redis rabbitmq vault-dev otel-collector
make run svc=realtime
```

The service binds Uvicorn workers to `127.0.0.1:8007`. WebSocket connect example:

```bash
wscat -c ws://localhost:8007/ws -H "Sec-WebSocket-Protocol: bearer.${JWT}"
```

### Running tests

```bash
make test svc=realtime
make test svc=realtime type=e2e
```

End-to-end tests open real WebSocket connections against the running service, publish synthetic events to RabbitMQ, and assert push delivery within SLO.

### Migrations

There are **no migrations** for this service. State lives in Redis (working memory) and connection memory; rebuild on restart is acceptable.

## 6. SLOs and SLAs

`sportlegion_realtime` is a **Tier 2** service (degraded service forces clients to fall back to polling against booking endpoints). Targets per [docs/quality-targets.md](../docs/quality-targets.md):

- Availability: **99.9%**.
- Push latency p95 (event arrival on broker → message sent on socket): **≤200 ms**.
- WebSocket connect handshake p95: **≤150 ms** (excluding TLS).
- Sustained connections per host: **≥30 000** at the documented worker count (per [ADR-0086](../docs/adr/0086-capacity-planning-baseline.md)).
- RTO: **≤2 minutes**.
- RPO: not applicable; in-flight messages may be dropped on worker crash, clients reconnect and resync via REST.

## 7. Cross-references

### Related ADRs

Realtime patterns: [0008](../docs/adr/0008-timing-and-ttl-constants.md), [0017](../docs/adr/0017-rabbitmq-event-bus.md).

Platform and infrastructure: [0031](../docs/adr/0031-active-active-application-deployment.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0086](../docs/adr/0086-capacity-planning-baseline.md), [0089](../docs/adr/0089-wireguard-mesh-network.md), [0090](../docs/adr/0090-edge-load-balancing-nginx-haproxy.md).

Inter-service contracts: [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### System documentation

- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — runtime topology and service map.
- [docs/DESIGN.md](../docs/DESIGN.md) — domain model, invariants, data flows.
- [docs/ROADMAP.md](../docs/ROADMAP.md) — phased delivery plan.
- [docs/quality-targets.md](../docs/quality-targets.md) — SLO / SLI / SLA catalogue.
- [docs/adr/](../docs/adr/) — full ADR index.
