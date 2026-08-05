# 0071. Service decomposition — nine services

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:**
  - 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).
  - 2026-05-15 — Amended (ninth service `sportlegion_marketing` added per [ADR-0107](0107-marketing-service-bounded-context.md); decomposition rationale extended to cover marketing as a distinct bounded context with its own campaign-orchestration / segmentation / experimentation / lifecycle-automation / attribution responsibilities, separated from `sportlegion_notifications` which retains pure delivery responsibility).

## Context

[ADR-0002](0002-service-boundaries.md) established three cooperating services as the original layout: `sportlegion_booking` (transactional core), `sportlegion_bot` (Telegram front-end), `sportlegion_ai` (RAG assistant). The HTTP-only inter-service communication rule and "no privileged back-channel" principle from that ADR remain intact and apply unchanged to the expanded set.

As the design has matured, several concerns have surfaced that do not naturally belong inside any of the three original services:

1. **Payment-provider integration** is currently scoped inside `sportlegion_booking` per [ADR-0015](0015-payment-provider-abstraction.md). Mixing PCI-DSS-relevant code paths with the rest of the booking core makes compliance scoping harder than it needs to be: the entire booking service inherits the audit footprint of the payment surface even though 90% of booking logic never touches a card. Subscription billing per [ADR-0068](0068-subscription-billing.md) compounds this — webhook handling, idempotent retry, reconciliation jobs, and provider-specific quirks deserve their own deployment lifecycle and their own incident response.

2. **Notification fan-out** (push, email, SMS, messenger templates) does not belong in `sportlegion_booking` either — it is a downstream consumer of events, not a business-rule owner. Keeping it inside booking forces the booking pod to maintain SDKs for FCM, APNs, SendGrid, Twilio, MSG91, WhatsApp Business via BSP, Telegram Bot API, Exotel voice/IVR, and so on. Each SDK has its own retry semantics, rate limits, and template approval workflow; their failure modes have nothing to do with bookings.

3. **Search infrastructure** ([ADR-0056](0056-search-infrastructure-admin-catalogue.md)) is a fundamentally different load profile from transactional booking. It rebuilds tsvector indexes on writes, runs aggregation pipelines for facets, and serves read-heavy queries with separate latency budgets. Putting it in booking means search-side optimisation work blocks on booking-side velocity.

4. **Analytics warehouse pipeline** ([ADR-0035](0035-analytics-boundary-cdc.md), Phase 19) is a separate operational discipline (Debezium connectors, ClickHouse loaders, dbt transformations, Airflow DAGs) with its own SLAs, its own deploy cadence, and its own failure modes. Coupling it into the booking deploy boundary means every dbt model change risks the booking release pipeline.

5. **Real-time delivery** (WebSocket / SSE for live availability, live class roster, live admin dashboards) has a fundamentally different connection model from request/response services — long-lived persistent connections, backpressure, fan-out semantics, sticky sessions. Embedding it in booking would force booking workers into long-running connection state, breaking the stateless-worker assumption that supports horizontal scaling.

6. **Marketing and growth-engineering** — campaign orchestration, audience segmentation, A/B experimentation, lifecycle communication automation, and attribution. These concerns sit at the intersection of warehouse marts, notifications send-list, and product-side rule engines. Initially they were folded implicitly into `sportlegion_notifications`, but that conflation bloated the notifications service beyond pure delivery and tangled bounded contexts. Carved out as `sportlegion_marketing` per [ADR-0107](0107-marketing-service-bounded-context.md) — notifications retains pure delivery, marketing owns campaign decisioning.

The three-service layout was a reasonable starting point. Each of the six concerns above has enough distinct technical and operational character that bundling it into one of the three originals creates more friction than separating it removes.

## Decision

The system is decomposed into **nine cooperating services**, with `sportlegion_marketing` carved out per [ADR-0107](0107-marketing-service-bounded-context.md). Each service owns a single concern, its own process lifecycle, and (per [ADR-0072](0072-database-per-service.md)) its own database. Inter-service communication remains HTTP-only for synchronous calls and RabbitMQ-only for asynchronous events, identical to the rule established in [ADR-0002](0002-service-boundaries.md).

### Service inventory

| Service | Responsibility | Sync inbound | Sync outbound | Async inbound | Async outbound | Primary data store |
|---|---|---|---|---|---|---|
| **sportlegion_booking** | Transactional core: users, catalog, sessions, bookings, availability | HTTP from bot, AI, web, payments, search, notifications, realtime | HTTP to payments | `payment.events`, `subscription.events`, `wearable.events` | `booking.events`, `user.events`, `service.events` | `sportlegion_booking_db` |
| **sportlegion_bot** | Multi-messenger conversation layer: Telegram + WhatsApp Business via BSP | HTTP from Telegram webhook, WhatsApp BSP webhook | HTTP to booking, AI | `notification.events` (subscription to user-targeted) | `interaction.events` | Redis FSM only (no Postgres) |
| **sportlegion_ai** | RAG assistant, multi-agent pipeline, prompt versioning, vector store | HTTP from bot, web, admin | HTTP to booking (read-only tools), notifications (HITL) | `corpus.events`, `wearable.events` | `ai.events`, `human.handoff.requested` | Qdrant + object storage |
| **sportlegion_payments** | Payment-provider integration: Stripe (EU+US, SEPA Direct Debit across EU) / Razorpay / Cashfree; subscription lifecycle; webhooks; reconciliation | HTTP from booking | HTTP to provider sandboxes | webhook events from providers | `payment.events`, `subscription.events` | `sportlegion_payments_db` |
| **sportlegion_notifications** | Fan-out delivery: push / email / SMS / messenger templates; per-platform messaging-window enforcement | HTTP from admin (manual sends) | HTTP to FCM / APNs / SendGrid / Twilio / MSG91 / WhatsApp BSP / Telegram Bot API / Exotel | `booking.events`, `payment.events`, `subscription.events`, `wearable.events`, `human.handoff.requested` | `notification.events` (sent / failed / bounced) | `sportlegion_notifications_db` |
| **sportlegion_search** | Catalog search, admin global search, faceted aggregation | HTTP from web, admin, bot, AI | none | `service.events`, `trainer.events`, `booking.events` (for admin search) | `search.events` (index-built / index-failed) | `sportlegion_search_db` + Postgres FTS, optional ElasticSearch later |
| **sportlegion_warehouse** | Analytics pipeline: Debezium consumers, ClickHouse loaders, dbt transformations, Airflow DAGs, reverse-ETL | none (consumer-only) | none | CDC events from booking / payments / notifications / search via Debezium → RabbitMQ | `analytics.events` (job started / finished / failed) | ClickHouse + `sportlegion_warehouse_metadata_db` (Airflow / dbt metadata) |
| **sportlegion_realtime** | Live updates over WebSocket / SSE: live availability, live class rosters, live admin dashboards | WebSocket / SSE from clients | HTTP to booking (read-only fetches) | `booking.events`, `service.events`, `class.events` | none | Redis pub/sub only (no Postgres for app data; optional `sportlegion_realtime_db` for connection registry if needed) |
| **sportlegion_marketing** | Campaign orchestration, audience segmentation, A/B experimentation, lifecycle automation, attribution | HTTP from admin / staff JWT | HTTP to notifications (delegated delivery), warehouse (read-only marts), AI (optional content gen) | `booking.events`, `payment.events`, `ai.events`, `warehouse.events` (broad consumer for lifecycle rules) | `marketing.events` (campaign / audience / experiment / automation / attribution) | `sportlegion_marketing_db` |

### Bounded contexts and ownership

Each service owns its data model and its publishable event taxonomy. No service ever reads another service's database directly (per [ADR-0002](0002-service-boundaries.md) and [ADR-0072](0072-database-per-service.md)). Cross-service data exchange happens through:

- **Synchronous HTTP** with end-user JWT or scoped service-identity JWT (see [ADR-0080](0080-service-to-service-auth.md)) — for "I need this answer right now"
- **Asynchronous RabbitMQ events** (see [ADR-0078](0078-inter-service-event-taxonomy.md), [ADR-0079](0079-rabbitmq-topology.md)) — for "this happened, whoever cares can react"

### Where the new responsibility lines fall

- **booking** retains: users, locations, sports, services, sessions, bookings, availability, time-off, role membership, audit log. Does *not* hold: payment-provider state, notification delivery state, search indexes, warehouse data.
- **payments** carves out from booking: payment intents, refunds, subscription state machine, provider-specific reconciliation, webhook idempotency. Booking still owns the *business* concept of "this booking has been paid" via a status field; payments owns the *operational* concept of "the actual money flow with the provider".
- **notifications** carves out from booking: per-channel SDK integration, template registry, delivery retries, bounce handling, messaging-window enforcement, opt-out registry. Booking publishes `booking.confirmed` and forgets about it; notifications decides who to notify, on what channel, with what template.
- **search** carves out from booking: tsvector indexes, search APIs, facet aggregation, search analytics. Booking publishes `service.created` / `service.updated`; search consumes and reindexes.
- **warehouse** is a pure consumer: it never publishes events that other services act on; it only emits operational events (job lifecycle) for observability.
- **realtime** is mostly stateless aggregation: subscribes to events, fan-outs to connected clients, fetches missing context from booking on demand.
- **marketing** carves out from notifications: campaign decisioning, audience segmentation, A/B experiments, lifecycle automation rules, attribution. Notifications retains pure delivery responsibility — marketing decides *what* to send and *to whom*; notifications decides *how* to deliver. Cross-service flow: marketing emits `campaign.dispatch.v1` → notifications resolves channel preferences and delivers.

## Consequences

**Easier:**

- **Compliance scoping shrinks.** PCI-DSS-relevant code lives in `sportlegion_payments` only — the rest of the system is out of scope. This makes a future SOC 2 / PCI audit cheaper and faster than auditing a monolithic booking surface.
- **Independent deploy cadence per service.** Notification template changes do not require a booking redeploy. dbt model changes do not risk transactional uptime. Search reindex tuning does not block booking work.
- **Failure isolation.** If `sportlegion_notifications` is down, bookings still confirm — notifications queue up in RabbitMQ and replay when the service comes back. If `sportlegion_search` is down, bookings still proceed — only search-driven UX is degraded. Without this decomposition each of these failures would have brought booking down with it.
- **Heterogeneous tech where it pays.** `sportlegion_warehouse` can have ClickHouse + dbt + Airflow without polluting booking's stack. `sportlegion_realtime` can have a different framework optimised for long-lived connections. `sportlegion_search` can experiment with ElasticSearch on its own database.
- **Ownership boundaries are explicit.** Eight bounded contexts with defined interfaces and an explicit event taxonomy make "who owns this behaviour" answerable from the code layout, rather than by convention inside a large booking module.

**Harder:**

- **Operational footprint multiplies.** Nine services × three hosts × HA = many running processes. Each needs deploy, monitoring, alerts, log streaming, backup (where applicable), runbook. The operational tooling investment in [Phase 17 ROADMAP](../ROADMAP.md) (OpenTelemetry, Prometheus, Loki, Jaeger, Grafana) is now load-bearing — not optional.
- **Distributed-system debugging.** A user-visible bug in "my booking didn't get confirmed" can now span booking → payments → RabbitMQ → notifications → bot. Trace correlation via `request_id` and OpenTelemetry traces is mandatory, not nice-to-have.
- **Eventual consistency surfaces.** Booking confirms instantly; the user's notification arrives milliseconds-to-seconds later via the async path. The UX must accept that "confirmed" and "you got an email" are separate events, not atomic.
- **Schema evolution requires event versioning.** Booking renames a field; events flowing into notifications and warehouse break unless events are versioned (per [ADR-0078](0078-inter-service-event-taxonomy.md)). Discipline cost is real.
- **Local-dev story complicates.** `make up` now starts nine services + RabbitMQ + Postgres + Redis + Qdrant + ClickHouse + Vault + Nginx. Docker-compose stack grows; cold-start on a developer laptop takes longer.
- **Testing matrix expands.** Integration tests now exercise inter-service boundaries: a booking flow test must validate that the corresponding event landed in RabbitMQ and was correctly consumed by notifications and warehouse.

## Alternatives considered

### Keep three services, accept internal modules

The original layout. Decision rejected because the five new concerns each have a different combination of (a) compliance scoping, (b) load profile, (c) failure-mode isolation requirements, and (d) deploy-cadence needs. Bundling them inside booking violates the same boundaries that made [ADR-0002](0002-service-boundaries.md) reject the modular-monolith alternative in the first place. The argument that worked then works now, only stronger.

### Decompose further (twelve to fifteen services)

Plausible decompositions that were considered and rejected:

- **`sportlegion_users`** as separate identity service. Rejected because user identity is so tightly coupled to booking authorization (RoleMembership, location-scoped permissions, audit-log subject) that splitting them creates a chatty service boundary with no isolation benefit. Identity stays in booking until there is a concrete reason to extract it (e.g. supporting login-only-no-booking products in the future).
- **`sportlegion_audit`** as separate audit-log service. Rejected because audit ownership belongs to the originating service per [ADR-0011](0011-interaction-log-vs-audit-log.md) — extracting it creates a coupling where booking *must* be able to reach the audit service to commit, otherwise audit goes silent. Audit-log writes happen in the same transaction as the action they describe.
- **`sportlegion_admin`** as separate admin web. Rejected because the admin surface (per [ADR-0044](0044-admin-panel-sqladmin-mvp.md)) is a *frontend* concern that consumes the existing booking, payments, search APIs. It will be a separate web project (`sportlegion_web` admin section) when frontends land — not a new backend service.

The nine-service line draws the boundary at "bounded contexts with materially different operational characteristics" rather than "every domain entity gets a service". The latter is the distributed-monolith trap.

### Single-database multi-service shared schema

Each service is its own process, but they all share one Postgres database with cross-service tables. Decision rejected — this re-introduces the schema-ownership and noisy-neighbour problems that [ADR-0072](0072-database-per-service.md) addresses. The whole point of separating services is that they can evolve their data models independently.

### Event-sourcing as primary inter-service contract

Every state change in every service is an event; current state is a projection. Plausible for a green-field design, but rejected because:
- Booking's invariants (no overlapping bookings, atomic capacity claims, idempotent payments) are easier to express against a normalised relational model with exclusion constraints than against an event-sourced log
- a single-writer apply model means event-sourcing's debugging cost (replay, projection rebuild) is a poor trade against simpler request/response semantics
- RabbitMQ events as a *secondary* fan-out channel give 80% of the loose-coupling benefit without forcing event-sourcing's data-model discipline on every service

Events are therefore used for **fan-out and decoupling**, not as the canonical state representation. Every service still owns a relational source of truth.
