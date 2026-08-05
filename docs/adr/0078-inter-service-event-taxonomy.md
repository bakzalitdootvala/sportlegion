# 0078. Inter-service event taxonomy — RabbitMQ exchanges, routing keys, schemas

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0017](0017-rabbitmq-event-bus.md) commits SportLegion to RabbitMQ as the asynchronous event bus. With three services that decision was light on specifics — there were few publishers, few subscribers, and the event surface was modest.

The nine-service decomposition in [ADR-0071](0071-service-decomposition-nine-services.md) and the multi-tenancy model in [ADR-0073](0073-multi-tenancy-organization.md) make the event taxonomy a first-class design concern. With nine services and dozens of event types per service, the questions are:

- **Exchange naming.** One mega-exchange or per-domain exchanges? Topic exchanges or direct?
- **Routing key schema.** What goes in the routing key vs in the payload? Tenant-scoped routing? Versioning?
- **Event payload schema.** Field conventions, required metadata, versioning, schema evolution rules.
- **Multi-tenant routing.** A consumer should be able to subscribe only to its tenant's events without inspecting payloads.
- **Versioning and breaking changes.** When booking renames a field that flows into notifications and warehouse, what stops everything from breaking?
- **Permissions.** Which services can publish to which exchanges? Subscribe to which queues?

A bad choice here freezes — once dozens of services-events-routing-keys are wired up, refactoring is a multi-quarter migration. A good choice here pays compounding interest as the system grows.

## Decision

The event taxonomy uses **per-domain topic exchanges** with **structured routing keys** including tenant scope, **versioned payload schemas** with explicit semantic versioning, and **per-service publishing permissions** enforced at the broker.

### Exchange naming convention

One **topic exchange per domain** (broadly, one per publishing service):

| Exchange | Type | Publisher | Consumers (typical) |
|---|---|---|---|
| `booking.events` | topic | sportlegion_booking | notifications, warehouse, search, ai, realtime, payments |
| `payment.events` | topic | sportlegion_payments | booking, notifications, warehouse |
| `subscription.events` | topic | sportlegion_payments | booking, notifications, warehouse |
| `user.events` | topic | sportlegion_booking | notifications, search, ai, warehouse |
| `service.events` | topic | sportlegion_booking | search, ai, warehouse, realtime |
| `class.events` | topic | sportlegion_booking | realtime, notifications, warehouse |
| `notification.events` | topic | sportlegion_notifications | warehouse |
| `wearable.events` | topic | sportlegion_booking | ai, notifications, warehouse |
| `corpus.events` | topic | sportlegion_ai | warehouse |
| `ai.events` | topic | sportlegion_ai | warehouse |
| `interaction.events` | topic | sportlegion_bot | warehouse |
| `cdc.events` | topic | Debezium connectors | warehouse |
| `human.handoff.requested` | topic | sportlegion_ai, sportlegion_booking | notifications, warehouse |
| `tenant.events` | topic | sportlegion_booking | all services (lifecycle: created/suspended/cancelled) |

Topic exchanges allow consumers to subscribe via routing-key patterns (`booking.confirmed.*` matches all confirmation events). Direct exchanges would force one queue per event type per consumer — operationally much heavier.

### Routing key convention

Routing keys follow this structure:

```
<domain>.<entity>.<action>.<tenant_id>.<location_id>
```

Where:
- `<domain>` matches the exchange (e.g. `booking`)
- `<entity>` is the affected entity (e.g. `booking`, `class`, `user`)
- `<action>` is the verb in past tense (e.g. `created`, `confirmed`, `cancelled`, `paid`)
- `<tenant_id>` is the tenant UUID (without dashes for routing-key length)
- `<location_id>` is the optional location UUID (omit for tenant-wide events)

Examples:

- `booking.booking.confirmed.abc1234567890.def4567890123` — booking confirmed at a specific location
- `booking.user.created.abc1234567890` — user created in a tenant (no location)
- `payment.payment.failed.abc1234567890.def4567890123` — payment failed
- `tenant.tenant.suspended.abc1234567890` — tenant lifecycle event

### Multi-tenant routing

Consumers subscribe with patterns that include tenant scoping:

- `booking.*.*.abc1234567890.*` — all booking events for tenant `abc...`
- `booking.booking.confirmed.*.*` — all confirmation events across tenants (used by warehouse and platform monitoring only)
- `booking.*.*.abc1234567890.def4567890123` — all booking events at one specific location

This allows per-tenant consumers (e.g. a tenant-specific webhook delivery worker) to subscribe only to their tenant's traffic. Cross-tenant subscriptions are permission-controlled (per the permission model below).

### Event payload schema

Every event carries a standard envelope plus a payload:

| Field | Type | Required | Purpose |
|---|---|---|---|
| `event_id` | UUID v7 | yes | Unique event identifier; used for idempotency |
| `event_type` | string | yes | Concrete type, e.g. `booking.confirmed` |
| `event_version` | semver string | yes | Schema version of this event type, e.g. `1.0.0` |
| `event_time` | RFC 3339 timestamp | yes | When event occurred (publisher's clock) |
| `tenant_id` | UUID | yes | Tenant scope of the event |
| `correlation_id` | UUID | yes | Request-id chain — same value across all events triggered by one user action |
| `causation_id` | UUID | optional | event_id of the event that caused this one (event chain tracing) |
| `actor` | object | yes | `{type: "user"|"service"|"system", id: ...}` |
| `payload` | object | yes | Event-type-specific data |
| `metadata` | object | optional | Per-event extras (e.g. user-agent, source IP) |

This envelope is broadly aligned with the [CloudEvents specification](https://cloudevents.io/) but adapted to SportLegion's tenant-scoped, multi-service context. Migrating to strict CloudEvents in the future is a non-breaking change.

### Schema evolution rules

Event schemas are **versioned per event type**. Rules:

- **Patch-version bumps** (`1.0.0` → `1.0.1`) — clarification, documentation, additional optional fields with defaults. Backward compatible. Consumers do not need to act.
- **Minor-version bumps** (`1.0.0` → `1.1.0`) — additive changes (new optional fields, new optional metadata). Backward compatible. Consumers can ignore the new fields.
- **Major-version bumps** (`1.0.0` → `2.0.0`) — breaking changes (removed fields, type changes, semantic changes). New event type emits at the **new** version; old consumers continue to receive `1.x` events for a deprecation window of 90 days; new consumers handle `2.x` directly. Publishers emit BOTH versions during the deprecation window.

The event taxonomy is documented in `docs/events/` with one file per event type:

```
docs/events/
├── booking.confirmed.md
├── booking.cancelled.md
├── booking.expired.md
├── payment.received.md
├── payment.failed.md
├── ... (one per event type)
└── README.md (index of event types and versions)
```

Each file contains the JSON schema, examples, list of consumers (defensive — services that the publisher has been told about), and the deprecation history.

### Schema registry

In production, the canonical schema for each event type lives in **`docs/events/schemas/`** as JSON Schema Draft 2020-12 files. The CI pipeline validates that:

- Every event published in tests matches the schema for its declared `event_type` and `event_version`
- Every consumer's expected schema is a subset of the producer's published schema (consumer-driven contract testing)
- Breaking changes increment the major version

A future enhancement would deploy a runtime schema registry (Apache Avro Schema Registry or RedPanda Schema Registry) for runtime validation. Within this deployment's scope the CI-time validation is sufficient.

### Permissions per service

Each service has narrow publishing permissions:

| Service | Can publish to |
|---|---|
| sportlegion_booking | `booking.events`, `user.events`, `service.events`, `class.events`, `wearable.events`, `tenant.events`, `human.handoff.requested` |
| sportlegion_payments | `payment.events`, `subscription.events` |
| sportlegion_notifications | `notification.events` |
| sportlegion_ai | `ai.events`, `corpus.events`, `human.handoff.requested` |
| sportlegion_search | (no publishing — read-only consumer) |
| sportlegion_warehouse | (no publishing — terminal consumer) |
| sportlegion_realtime | (no publishing — terminal consumer) |
| sportlegion_bot | `interaction.events` |

A service that publishes outside its allowed set gets a permission error from RabbitMQ. Enforcement is via the topology in [ADR-0079](0079-rabbitmq-topology.md).

Subscriptions are looser — most events are broadly readable. Sensitive events (`tenant.suspended`, `human.handoff.requested`) require subscription approval in the broker permissions matrix.

### Idempotency at consumer side

Every event has a unique `event_id`. Every consumer maintains an idempotency table — `processed_events(event_id PRIMARY KEY, processed_at, consumer_name)` — and refuses to re-process an event already seen. This protects against:

- RabbitMQ at-least-once delivery (the same event may be delivered twice during failover)
- Consumer crash mid-processing (re-delivery on restart)
- Manual replay during incident response

Idempotency is mandatory for every consumer; it is part of the event-handling boilerplate.

### Correlation and causation

`correlation_id` chains events that come from one user action:

- User clicks "confirm booking"
- Booking emits `booking.confirmed` with `correlation_id = R1`
- Notifications consumes, schedules SMS, emits `notification.scheduled` with `correlation_id = R1, causation_id = <booking.confirmed.event_id>`
- Warehouse consumes both events with `correlation_id = R1`
- Grafana / Jaeger trace UI groups by `correlation_id` — one user action, full causal graph

This makes distributed-system debugging tractable.

### Replay / dead-letter handling

Events that fail processing repeatedly land in a dead-letter exchange (per [ADR-0079](0079-rabbitmq-topology.md)). Operators can:

- Inspect dead-letter contents
- Replay individual events after fixing a consumer bug
- Discard events that are no longer relevant

Replay is a sensitive operation — must be audited, must respect idempotency (the consumer has the `event_id` and refuses double-processing).

## Consequences

**Easier:**

- **Predictable subscription patterns.** A new consumer knows exactly what routing pattern to subscribe to — `booking.booking.confirmed.<tenant>.*` — without having to inspect events at runtime.
- **Multi-tenant routing without payload inspection.** A per-tenant consumer subscribes to `<exchange>.*.*.<tenant_id>.*` and never sees other tenants' events. RBAC at broker level.
- **Schema discipline.** Event versioning + CI-time validation prevents drift. Breaking changes are explicit; consumers are not silently broken.
- **Distributed tracing is solved.** `correlation_id` + `causation_id` give end-to-end visibility from user click to warehouse fact-row.
- **Idempotency boilerplate.** Every consumer follows the same pattern; reusable across services.

**Harder:**

- **Discipline cost is real.** Enforcing the routing-key schema, the envelope, the versioning — every developer must know it. Mitigated by a shared `sportlegion_events` library (Python package) that builds and validates events.
- **Routing key length.** Tenant + location UUIDs make routing keys long (50+ characters). AMQP 0-9-1 encodes the routing key as a *shortstr*, which caps the **entire key** at 255 bytes — not each segment. The scheme above lands around 90 bytes, so it fits with real margin, but the budget is one shared 255 and adding a third UUID-shaped segment would consume most of what is left. It also means the broker uses more memory for per-key bindings.
- **Per-event-type files in docs/events/.** Dozens to hundreds of event-type files. Mitigated by code generation — the publisher's event class auto-generates the schema file, ensuring code/doc sync.
- **Schema registry is missing.** CI-time validation catches schema bugs at PR time but not at runtime if a misconfigured publisher slips through. Acceptable trade-off at this scale; a higher-volume deployment would add a runtime registry.
- **Major-version migrations need dual-publish windows.** A breaking change requires the publisher to emit BOTH versions for 90 days. Operationally annoying; cost of getting events right.

## Alternatives considered

### Single shared exchange, all events flow through one bus

One mega-exchange `sportlegion.events`, every event regardless of source. Decision rejected because:

- No publisher-side permission boundary — every service that can publish, can publish anything
- Routing-key prefix becomes the only way to namespace; one off-spec routing key breaks routing
- Operational visibility (`rabbitmqctl list_exchanges`) becomes useless — one exchange dominates everything

Per-domain exchanges naturally encode publisher boundaries.

### Direct exchanges instead of topic

Each event type gets one exchange. Decision rejected because:

- Number of exchanges grows linearly with event types — dozens or hundreds
- Per-tenant routing requires post-payload filtering by consumers
- Topic-based filtering at broker level is dramatically more efficient

Topic exchanges are designed for this exact use case.

### Avro / Protobuf payloads instead of JSON

Binary payload formats with strong schema enforcement. Decision rejected because:

- Operational tooling (RabbitMQ Management UI, debugging in dev, log inspection) is much easier with JSON
- No clear performance benefit at SportLegion's scale (events are small, broker is not the bottleneck)
- Adds tooling dependency (Avro schema compiler, Avro libraries in every service)

JSON with JSON Schema validation provides 80% of the benefit at 20% of the operational cost.

### Use Kafka topics instead of RabbitMQ exchanges

Kafka's log-based model has different trade-offs (long-term replay, partitioned ordering, per-partition consumer groups). [ADR-0017](0017-rabbitmq-event-bus.md) already chose RabbitMQ and committed to its model; this ADR works within that decision.

If a future use case (event sourcing, ML retraining over historical events) needs Kafka semantics, it is a sidecar — Kafka for event-sourcing, RabbitMQ continues for fan-out.

### One queue per consumer, one exchange per event type

A "fully expanded" topology. Decision rejected because operational footprint is enormous (N consumers × M event types = N×M queues). Topic-routing within fewer exchanges is dramatically more efficient.

### CloudEvents-strict envelope from day one

Use CloudEvents specification verbatim (`ce_id`, `ce_specversion`, etc.). Decision deferred — current envelope is CloudEvents-aligned but not strict, allowing for project-specific fields (`tenant_id`, `correlation_id`). Future strict-CloudEvents migration is non-breaking (additive renames + dual-key publishing during transition).
