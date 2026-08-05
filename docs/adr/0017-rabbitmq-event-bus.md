# 0017. RabbitMQ as the event bus and Celery broker

- **Status:** Proposed
- **Date:** 2026-04-09
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-09 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

A running booking service has a handful of side effects on every interesting transition. A booking is confirmed: the customer needs a notification, analytics want a counter incremented, the audit log needs a row, a reminder has to be scheduled. An admin uploads a document: the AI ingestion pipeline parses, chunks, embeds, upserts; none of that needs to block the admin's HTTP response. A payment provider sends a webhook: it should be dispatched to a handler, acknowledged quickly, and retried if we can't commit immediately.

Three shapes of asynchronous work meet here:

1. **Domain event fanout** — one cause, several independent reactions. Publisher does not know consumers.
2. **Scheduled and retryable tasks** — Celery's bread and butter. Expire-holds jobs, reminder dispatch, ingestion steps.
3. **Durable inbox** — a provider webhook must be retained even if the handling service is momentarily down, so retries can succeed against the original event.

A single transport choice has to serve all three without introducing accidental coupling between them.

Two candidates:

- **Redis streams + Celery/Redis broker**. One ephemeral store for cache, sessions, queue, pub/sub. Simple, one thing to run. Poor fit for durable delivery: Redis pub/sub has no persistence, and Redis streams have weaker at-least-once guarantees than a proper message broker.
- **RabbitMQ + Redis**. Two stores, two roles: RabbitMQ owns durable messaging, Redis owns ephemeral cache and state. Harder to set up; clearer blast radii; production-grade durability and routing primitives.

## Decision

**RabbitMQ is the event bus and the Celery broker. Redis is the ephemeral store — cache, FSM, rate-limit counters, refresh-token blocklist.**

### Topology

One RabbitMQ instance runs on the primary host (Phase A) alongside the application. Three kinds of exchange:

- **`sportlegion.events`** — a topic exchange for domain events, durable. Routing keys follow a `<aggregate>.<verb>` naming convention: `booking.created`, `booking.confirmed`, `booking.cancelled`, `payment.succeeded`, `payment.failed`, `user.registered`, `ai.document.uploaded`, `ai.document.indexed`, `catalog.service_updated`.
- **`celery`** — Celery's own direct exchange, for task queues. Owned by the Celery broker configuration, not touched by application code.
- **`sportlegion.dlx`** — a dead-letter exchange. Messages that exceed their redelivery count route here and land in `q.dlq` for manual review.

### Queues and bindings

Each business consumer has its own durable queue with explicit bindings, so the publisher does not know or care about consumer topology:

| Queue | Bound routing keys | Consumer |
| --- | --- | --- |
| `q.notifications` | `booking.confirmed`, `booking.cancelled`, `booking.reminder_due` | Notification sender (email, Telegram message) |
| `q.ai_ingestion` | `ai.document.uploaded` | AI worker: parse, chunk, embed, upsert |
| `q.audit` | `admin.*`, `user.role_changed`, `payment.*` | Audit log writer (cross-check against synchronous log) |
| `q.analytics` | `booking.*`, `ai.query.*` | Analytics aggregator (feeds Prometheus business metrics) |
| `q.dlq` | — (DLX) | Operator tooling; manual inspection and replay |

A new consumer is a new queue with a new binding, zero changes to the publisher.

### Delivery guarantees

All exchanges and queues are declared `durable=True`; messages are published with `persistent=True`. RabbitMQ fsyncs to disk before acknowledging publish. Consumers acknowledge messages explicitly after successful processing.

- Publisher confirms: the publishing service (`aio-pika`) waits for broker confirmation before returning success to its caller. A publish that returns success is committed to disk.
- At-least-once: consumers must be idempotent. Every event carries a UUID; consumers maintain a compact "processed events" table and discard duplicates. This is cheap and closes the rare-but-real replay gap.
- Redeliveries: a message negatively acknowledged returns to the queue; after N redeliveries it routes to the dead-letter exchange.

### Dual publish for realtime UX

Some events have both durable consumers (analytics, audit) and realtime consumers (a browser tab waiting for a booking status update via SSE). RabbitMQ is designed for durability; Redis pub/sub is designed for instant fanout. The two do not compete — they cover different latency and durability envelopes.

The pattern: the publishing service emits the event to `sportlegion.events` (durable) *and* to a matching Redis pub/sub channel (`booking:events:{user_id}`). Durable consumers read from RabbitMQ; the SSE endpoint subscribes to Redis. A subscriber that misses a Redis pub/sub message has no retry; that is acceptable for an SSE reconnect flow, where the client will refetch state on reconnect anyway.

### Celery integration

Celery's broker URL points to the same RabbitMQ instance. Celery's result backend remains Redis — Redis is excellent at key-value lookup, which is what Celery's result backend actually does. RabbitMQ is not the right tool for storing arbitrary result bodies indexed by task id.

### Observability

- RabbitMQ Management UI on port 15672, behind Cloudflare Zero-Trust Access.
- `rabbitmq_prometheus` plugin exposes metrics on `/metrics`; Prometheus scrapes. Dashboards in `ops/grafana/rabbitmq.json`.
- Alert rules: `q.ai_ingestion` depth > 100 (ingestion stuck), `q.dlq` depth > 0 (requires human attention), consumer lag > 30s on any queue.
- Every event published and consumed emits an OpenTelemetry span with the routing key as an attribute, so Jaeger shows the full publish-consume chain as a connected trace.

## Consequences

**Easier:**

- Three stores, three clean roles. A Redis incident degrades caching and realtime UX; a RabbitMQ incident degrades async workflows; neither can take the whole system down by itself.
- Adding a new consumer (notification variant, analytics aggregation, a future CDP sync) is a new queue with a new binding. No publisher changes, no coordination.
- Durable webhook handling. A payment webhook delivered to us can be acknowledged to the provider immediately and processed later; if the handler crashes, the message is redelivered.
- Celery gains the production-default broker. The library has more field-tested paths with RabbitMQ than with Redis.

**Harder:**

- One more service in the deployment. RabbitMQ needs memory (~200 MB baseline), disk for durability, a healthcheck, and its own backup policy (exports, queue redeclaration on recovery).
- Developers have to think about consumer idempotency. "At-least-once" is the guarantee, not "exactly once". A consumer that writes the same row twice is a bug waiting to surface.
- The publishing API is slightly heavier than a direct function call: `aio-pika` connection, channel, publisher confirms. A small helper (`events.publish(routing_key, payload)`) hides this from business code.

## Alternatives considered

### Redis-only (broker + pub/sub + streams)

Simpler operationally, one fewer thing to run. Redis streams have improved over time, but durability under memory pressure is still weaker than RabbitMQ. For domain events we care about losing, the trade-off does not pay. Redis pub/sub remains in use for the realtime-fanout role where its weaker guarantees are fine.

### Kafka

Industrial-grade for event streams. Overkill for our volumes (a handful of events per second), and operationally heavier than RabbitMQ by a non-trivial margin (ZooKeeper or KRaft, larger disks, more memory). The right choice in a different system; wrong here.

**When we'd switch.** This is not a permanent rejection. Move to Kafka (or revisit NATS JetStream) when any two of the following hold for ≥ 30 consecutive days:

- Sustained outbound publish rate > 5,000 msg/s on any one exchange. Current capacity envelope is ~1,000 msg/s before queue-depth alerting fires.
- A consumer needs replay beyond the DLX semantics — i.e., "let me re-read the last 7 days of `booking.created` from offset 0 to backfill a new analytics fact" without re-emitting from the source. RabbitMQ does not give us log-shaped consumers; Kafka does natively.
- The CDC pipeline ([ADR-0035](0035-analytics-boundary-cdc.md)) saturates Debezium → RabbitMQ throughput. Debezium's first-class sink is Kafka Connect; on Kafka, CDC pipelines are operationally cheaper.
- Three or more independent analytics consumers need to read the same event stream at materially different paces (real-time dashboard, hourly batch, weekly model retrain). RabbitMQ requires per-consumer queues with copies; Kafka serves them all from one log.
- Compaction-based topic semantics are needed (e.g., a "current state of every trainer" topic where last-write-wins per key). RabbitMQ has no native equivalent.

A switch would be staged: introduce Kafka for a specific high-throughput stream (likely the CDC pipeline) while RabbitMQ continues to serve domain events and Celery's broker. Document as a new ADR (`Superseded by ADR-NNNN`) with the actual triggering metric attached.

### NATS JetStream

Similar promises to RabbitMQ with a lighter footprint, and one ecosystem we could see ourselves adopting. RabbitMQ wins on Celery's first-class support and on the operational familiarity of the management UI; NATS is on the list for a future re-evaluation.

### Postgres-as-queue (LISTEN/NOTIFY or `pgmq`)

Attractive because it collapses the stack by one service. Works for modest volumes and simple patterns. Starts to hurt when consumers want topic routing, dead-letter handling, or inbound webhook durability at scale. The right answer for a smaller system; a stepping stone we are deliberately skipping.
