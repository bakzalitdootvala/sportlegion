# 0011. Interaction log and audit log as separate tables

- **Status:** Proposed
- **Date:** 2026-04-07
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-07 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Two recording needs meet on the bot's handler path and, viewed from ten thousand feet, they look similar: "write a row every time something interesting happens." A closer look makes them two entirely different concerns, with different retention, different audiences, and different blast radii when things go wrong.

**Audit log.** Who changed what in the transactional catalogue. An admin elevates a user to `ADMIN` role at the Bandra location; a trainer's price override is updated; a booking is marked `NO_SHOW`. These writes are part of the governance story. A regulator, a support agent investigating a dispute, or a curious partner is the audience. Retention is long (years). Losing an audit row is a correctness concern. Volume is modest — ops per admin action.

**Interaction log.** Every message the bot handled, every callback a user clicked, every command pressed. The audience is product analytics and our own support team ("why did this user abandon the booking flow?"). Retention is months, not years. A lost interaction row is noise, not a correctness problem. Volume is large — one row per user touch, often several per conversation.

Collapsing these into one table — either by adding columns for the union of use cases or by squinting and calling it "audit" — produces a schema that serves neither need well. The audit log becomes noisy; the interaction log becomes a compliance asset the team has to be careful with.

## Decision

Two tables, two lifecycles, two retention policies.

### `audit_logs`

Maintained by `sportlegion_booking`. Written synchronously inside the same transaction as the mutation it records, so audit is either both committed or both rolled back. A failure to write the audit row fails the whole mutation.

Columns:

| Column | Type | Role |
| --- | --- | --- |
| `id` | `uuid` | Primary key |
| `actor_user_id` | `uuid` FK to `users` | The human (or system) that performed the action |
| `actor_membership_id` | `uuid` FK, nullable | Which role they were acting under at the time |
| `action` | `text` | Semantic code (`booking.marked_no_show`, `trainer.price_override_changed`) |
| `entity_type` | `text` | The entity being modified |
| `entity_id` | `uuid` | Its id |
| `before` | `jsonb` | Snapshot of the relevant fields before the change |
| `after` | `jsonb` | Snapshot after |
| `ip_address` | `inet`, nullable | Source address |
| `user_agent` | `text`, nullable | Source user agent |
| `trace_id` | `text`, nullable | W3C trace id for correlation |
| `created_at` | `timestamptz` | |

Retention: 2 years. Partitioned by month via `pg_partman`.

Access: admin-only endpoints; every read is itself audit-logged as `audit.read`.

### `interactions`

Maintained by `sportlegion_bot`. Written asynchronously from the bot's request path: a middleware captures the event, pushes it onto a lightweight in-process queue, and a background worker commits it. A failure here is **fail-open** (see ADR-0006) — the user-facing handler is never blocked by an interaction-log write.

Columns:

| Column | Type | Role |
| --- | --- | --- |
| `id` | `uuid` | Primary key |
| `user_id` | `uuid` FK, nullable | Resolved SportLegion user id if known |
| `telegram_user_id` | `bigint`, nullable | Raw Telegram user id, for pre-auth events |
| `chat_id` | `bigint` | |
| `interaction_type` | `text` | `command` \| `message` \| `callback` \| `inline_query` \| `other` |
| `feature` | `text` | `catalog` \| `booking_flow` \| `admin` \| `ai` \| `other` — dashboardable axis |
| `command` | `text`, nullable | The parsed command if the update was one |
| `fsm_state` | `text`, nullable | The FSM state at time of event |
| `payload_sanitised` | `jsonb` | The relevant fields of the update, with secrets redacted (see ADR-0012) |
| `trace_id` | `text` | Correlation with API-side spans |
| `created_at` | `timestamptz` | |

Retention: 90 days. Partitioned by month. Subject to the same privacy controls as other PII — a user's `DELETE /v1/me` cascade removes their interactions.

### What neither table does

- **Neither table is the source of truth for business state.** The audit log records that a booking was confirmed; the `bookings` table holds the fact that it is confirmed. A reconciliation job ensures the two agree.
- **Neither table is used for real-time analytics.** Aggregations happen downstream via RabbitMQ `ai.query.submitted` and `booking.*` events into a Prometheus-backed analytics stream; the tables are for point-in-time lookup, not dashboards.

### When in doubt

A new event is an **audit log** entry if a human would want to see it years from now as evidence of a decision. It is an **interaction log** entry if it documents how a user moved through a surface. Most cross-boundary actions produce both: a user cancelling their booking generates an interaction row ("clicked Cancel") and an audit row ("booking.status_changed"). The two carry a shared `trace_id` and can be joined by anyone who needs the full picture.

## Consequences

**Easier:**

- Retention policy is simple: 2 years for the audit log, 90 days for interactions. No conditional cleanup by row kind.
- Performance characteristics are right-sized. The audit log is a modest append-only table; the interaction log is a large append-only table. Partitioning strategy for each is tuned to its volume.
- A regulator's "show me all admin actions on this user" query does not drown in chat-handler chatter.
- A product analyst's "where did users drop out of the booking flow?" query does not risk reading through admin action rows.
- Failure semantics are explicit: audit writes fail the whole transaction, interaction writes never block the handler.

**Harder:**

- New contributors have to learn which table to write to. The decision rule above goes in `CONTRIBUTING.md` and `audit_logs.py` / `interactions.py` carry a module docstring that points to this ADR.
- Cross-table lookup ("who was the admin during this user's support case?") requires joining by `trace_id`, not a direct foreign key. That is correct — the two events are different — but it is one extra step that a single table would save.

## Alternatives considered

### One table, `events`

Attractive because it's flexible. Painful because every query has to filter by a `kind` discriminator, every retention rule has to be conditional, and the governance audience ends up reading through thousands of "user pressed /start" rows. Rejected as a premature generalisation.

### Interactions in a separate analytics store (ClickHouse, BigQuery)

Correct at scale. Overkill at the reference deployment's scale — adds a store we would otherwise not need. The interaction log in Postgres is a stepping stone; if volume becomes a problem, we export to a proper analytics store with a pipeline we can review later.

### Skip the interaction log entirely

Cheapest. Loses the ability to answer "why did this user abandon?" which is one of the more useful debugging tools a live bot has. Rejected as a false economy.
