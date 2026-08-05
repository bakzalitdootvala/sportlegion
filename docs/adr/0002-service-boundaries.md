# 0002. Service boundaries and HTTP-only inter-service communication

- **Status:** Proposed
- **Date:** 2026-04-01
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-01 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

SportLegion is delivered as three cooperating services — `sportlegion_booking` (the transactional core), `sportlegion_bot` (the Telegram front-end), and `sportlegion_ai` (the RAG assistant). They could be structured as a single deployable with internal module boundaries, as independent services sharing a database, or as independent services communicating only through public interfaces. Each choice carries different consequences for coupling, deploy cadence, and the ability to reason about data ownership.

The first non-trivial temptation in this layout is to let the bot talk directly to the booking database "because it's already there". That path rapidly erases the boundary: ORM models leak out of `sportlegion_booking`, two services own the same schema from different angles, and any migration becomes a coordinated two-service release.

## Decision

Each service owns a single concern, owns its own process lifecycle, and communicates with the others only over HTTP. Specifically:

- **`sportlegion_booking`** owns the canonical database schema and is the only service that runs Alembic migrations. It is the source of truth for users, bookings, catalog, payments, and audit.
- **`sportlegion_bot`** holds no database tables. Every piece of data it shows or mutates flows through the booking HTTP API, authenticated with JWT just like any external client. Its only local persistence is FSM state in Redis.
- **`sportlegion_ai`** holds its own Qdrant vector index and reads from object storage for document ingestion. It never reads the booking database. Calls into the AI service go through HTTP and are authenticated per request.
- Cross-service events that don't need a synchronous response flow through RabbitMQ, not through direct HTTP calls. Synchronous HTTP stays reserved for "I need an answer to this question right now".

No service has a privileged back-channel. The same authentication and authorization apply to internal callers as to external ones.

## Consequences

**Easier:**

- Each service can be deployed independently. A bot change does not require a booking redeploy.
- Schema ownership is unambiguous. Alembic lives in exactly one service; other services cannot silently depend on internal column names.
- The public API is continuously exercised by internal callers, which catches integration regressions before external clients see them.
- Future web frontend or mobile client is a fourth HTTP consumer, not a structural change.

**Harder:**

- A bot call now crosses a network boundary and pays latency plus serialisation overhead that an in-process call would not. In practice this is dwarfed by LLM and database latency, but it must be planned for in hot paths (availability queries) via caching.
- An HTTP round trip can fail in ways an in-process call cannot: timeout, partial write, retry. Every write-path call carries an idempotency key and is wrapped by a circuit breaker (see ADR-0005 and ADR-0006).
- Two kinds of contract now need review: the JSON shape and the HTTP behaviour (status codes, caching headers). Both are captured in the OpenAPI spec and exercised by Schemathesis in CI.

## Alternatives considered

### Modular monolith

A single FastAPI process with booking, bot, and AI as Python modules. Cheaper to operate and easier to refactor internally, but collapses the deploy boundary: any AI dependency change forces a bot redeploy, and the bot's long-lived webhook connection shares a process with transactional code.

### Shared database across services

The bot and AI service reading directly from Postgres. Appealing because the data is already there, but it erases ownership. Any schema change becomes a cross-service coordination problem, and two services end up implementing the same domain logic in slightly different ways.

### gRPC between services

Stronger typing on the wire than JSON-over-HTTP. The benefit is small at three services; the cost is additional tooling (proto compilation, separate gateway for browser clients) and a second wire format that doesn't compose with Cloudflare's HTTP-oriented features. Rejected as over-specified for our scale.
