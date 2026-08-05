# 0053. AI integration patterns: inbound, outbound, write-back, human-in-loop

- **Status:** Proposed
- **Date:** 2026-04-23
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-23 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

`sportlegion_ai` is one of three services ([ADR-0002](0002-service-boundaries.md)) and touches almost every other part of the system: the bot calls it, the booking service asks it for suggestions, it reads catalogue data to answer questions, its observations feed the analytics pipeline, and sometimes a human operator needs to step in.

Four distinct integration directions, each with its own contract shape, failure mode, and governance requirement:

1. **Inbound** — other services (and the admin UI) ask AI a question.
2. **Outbound reads** — AI reads from other services to build context.
3. **Write-back** — AI observations and drafts propagate back to system state.
4. **Human-in-loop** — escalation to a human operator.

Without an explicit ADR these directions accrete ad-hoc wiring: a direct DB connection here, a synchronous call there, a "just for now" write path that calcifies. This ADR pins each direction to an explicit pattern and forbids the shortcuts.

## Decision

### 1. Inbound: callers → AI

Callers of `sportlegion_ai`:

- `sportlegion_bot` — primary caller, handles user turns via RAG.
- `sportlegion_booking` — asks AI for suggestions (service recommendations, smart defaults).
- Admin UI ([ADR-0044](0044-admin-panel-sqladmin-mvp.md)) — live-preview for few-shot editing and prompt testing.

#### Synchronous HTTP

- `POST /v1/answer` — main entry point.
  - Request: `{user_id?, locale, intent_hint?, text, context?, caller_metadata}`.
  - Response: `AnswerEnvelope` ([ADR-0028](0028-multi-agent-role-decomposition.md)) — answer + citations + disclaimers + trace_id.
  - Timeout budget: 12s (synthesis p99 budget per [ADR-0032](0032-slo-and-error-budget-policy.md)).
- `POST /v1/answer/stream` — SSE variant for the bot "typing…" UX.
  - Same request/response shape; response is a stream of chunks ending with the final envelope.
- `POST /v1/admin/preview` — admin-only, behind role-gated auth. Accepts a candidate prompt or few-shot set and runs a single answer with verbose telemetry. Used by the admin UI's prompt editor.

Authentication between services: mTLS + signed JWT with `iss=service_name` ([ADR-0014](0014-auth-jwt-rotation.md)). The admin-preview endpoint additionally requires the caller JWT to carry the `admin` role claim.

Rate limiting: per-caller token bucket at AI ingress. Bot gets a generous bucket (user-facing); booking gets a tighter one (background enrichment); admin gets the tightest (protects prod LLM budget from curious clicking).

#### Asynchronous via RabbitMQ

- Consumer: `ai.document.uploaded` — triggered by booking service / admin when a new FAQ/policy/procedure doc is stored. AI ingests (chunk → embed → upsert into Qdrant per [ADR-0051](0051-qdrant-usage-patterns.md)).
- Consumer: `ai.corpus.reindex_requested` — manual or scheduled full re-ingest, routed to the OpenAI Batch API flow ([ADR-0041](0041-openai-batch-api-for-offline-workflows.md)).
- Consumer: `ai.eval.scheduled` — scheduled eval runs against the labelled sets.

Async inbound is for **ingestion and background work**, not user turns. User turns are always synchronous (request/response), because the caller (bot) needs the answer.

### 2. Outbound reads: AI → other services

All outbound reads from AI to other services go through **tools** defined per [ADR-0026](0026-tool-calling-scope-and-injection-defense.md):

- Read-only. Always.
- Through the **public API** of the target service — never a direct connection to that service's Postgres. `sportlegion_ai` has no credentials to `sportlegion_booking`'s database.
- Scoped to narrow, purpose-built endpoints: `lookup_service(service_id)`, `availability_check(trainer_id, window)`, `lookup_master(trainer_id)`, `location_details(location_id)`.
- Timeout: aggressive (2s default, raised to 4s for `availability_check` which hits indexes over long ranges).
- Retry budget: 1 retry on network error, then fail-open — AI proceeds with best-effort context and a grounding disclaimer ([ADR-0006](0006-fail-open-for-auxiliary-systems.md)).
- Identity propagation: tool calls carry the JWT from the inbound request; downstream services enforce their own authorization. AI cannot escalate privileges by calling a tool.

Outbound reads are **not** permitted to fetch PII that the AI doesn't need for the current turn. Each tool's return schema is explicitly the minimum field set; tool calls that return richer data violate the contract and are rejected at boot by schema validation.

### 3. Write-back: AI → system state

This is the most failure-prone direction in any AI system. Our policy is strict:

#### Rule: no direct writes

`sportlegion_ai` has no write credentials to any other service's database. It never initiates a state change through a synchronous API either. The two acceptable write-back patterns are:

#### Pattern 3A: `ai_drafts` review queue

AI produces a structured artefact; it lands in an `ai_drafts` table in the owning service's database; admin reviews and confirms before any real state change.

- Example flow: a user chats with the bot about rebooking. AI emits `draft_booking_plan` skill output ([ADR-0052](0052-ai-skills-above-tools.md)). That draft is written as a row in `sportlegion_booking.ai_drafts` via the booking service's API (`POST /v1/drafts`, authenticated as AI). Admin sees the draft in the admin UI ([ADR-0044](0044-admin-panel-sqladmin-mvp.md)); if approved, admin clicks "apply" and the booking service creates the actual booking.
- `ai_drafts` schema includes: `id`, `service_name` (source), `draft_type` (booking_plan / canned_response / faq_gap / etc.), `payload_json`, `confidence`, `trace_id`, `created_at`, `status` (pending / approved / rejected / expired), `reviewed_by`, `reviewed_at`, `applied_at`.
- TTL: pending drafts expire after 72h. Expired drafts stay for audit but cannot be applied.

No AI output ever mutates user-visible state without this human step. This is the write-path safety invariant of the entire system.

#### Pattern 3B: observation events

AI publishes events describing what it observed. Consumers decide whether and how to act.

- `ai.signal.faq_gap` — repeated retrieval failures on a topic suggest the FAQ doesn't cover it. CMS pipeline consumes, flags in admin.
- `ai.signal.user_preference_observed` — soft preference inferred from conversation ("user seems to prefer evening slots"). User-profile service consumes with low weight.
- `ai.metric.*` — non-actionable observational metrics routed to analytics via CDC ([ADR-0035](0035-analytics-boundary-cdc.md)).

Each event carries: `event_schema_version`, `produced_at`, `trace_id`, `confidence` (0–1), `source_generation_id` (Langfuse ID for replay), `correlation_id` (ties back to the originating user turn).

Consumers are **never obligated** to act on these signals. The events are advisory. A consumer that treats them as commands is misusing them — enforced by review, not by schema.

#### What's explicitly not allowed

- `ai.command.create_booking` or any `ai.command.*` topic where AI tells another service what to do. Doesn't exist. AI doesn't issue commands.
- Direct SQL from `sportlegion_ai` to any other service's DB.
- Synchronous write calls from AI to booking/catalogue APIs.
- "Temporary" write capabilities to unblock a demo. There is no temporary in prod.

### 4. Human-in-loop escalation

Triggers:

- Safety Agent ([ADR-0028](0028-multi-agent-role-decomposition.md)) verdict = `blocked` OR `handoff`.
- Intent router returns `needs_human` (explicit off-topic or sensitive categories).
- User explicitly asks for a human.
- Self-RAG critic gives up ([ADR-0050](0050-self-rag-critic-loop.md)) AND the intent is high-stakes (payments, complaints, safety).

Mechanism:

1. Bot replies with a canned "a human will get back to you shortly" message.
2. `human.handoff.requested` event published with: `user_id`, `chat_id`, `conversation_summary`, `trace_id`, `reason`, `urgency`.
3. Admin panel surfaces a handoff queue, ordered by urgency and age.
4. Operator picks up in admin UI, sees conversation transcript, replies through the admin UI (messages sent via `sportlegion_bot` public API on behalf of the operator identity — marked in the chat as "Operator Name").
5. While a handoff is active, AI **does not** produce autonomous replies in that chat. Any inbound user message is routed to the operator queue, not the synthesis pipeline.
6. Operator ends the handoff with either `resolved` (conversation ends) or `return_to_bot` (AI resumes from the next message).
7. `human.handoff.resolved` event published with outcome + tags. Analytics pipeline ingests for quality tracking.

SLA targets ([ADR-0032](0032-slo-and-error-budget-policy.md)):

- Business hours: handoff pickup within 15 minutes.
- Out-of-hours: queued; user notified of expected response time based on opening hours of their location.
- Expired handoffs (>24h without pickup): re-queued with `urgency=elevated`, user notified.

### Schema governance across all four directions

- Every AI-facing contract (inbound DTO, write-back event schema, outbound tool signature) is versioned per [ADR-0036](0036-api-versioning-and-deprecation.md).
- PRs that change a contract require two reviewers — one from AI and one from the owning service.
- Event schemas live in a shared `events/` folder in each service's repo. No cross-repo shared library ([ADR-0002](0002-service-boundaries.md), [ADR-0046](0046-dto-layering-and-mapping.md)) — each service maintains its own DTO for events it publishes and consumes, typed against the published schema.

### Observability across all four directions

Every integration direction propagates `trace_id` ([ADR-0018](0018-opentelemetry-collector.md) OTel). Counters:

- `ai_integration_inbound_requests_total{caller, endpoint, status}`
- `ai_integration_outbound_tool_calls_total{tool, target_service, outcome}`
- `ai_integration_writeback_drafts_total{draft_type, disposition}` — `disposition ∈ {pending, approved, rejected, expired}`
- `ai_integration_writeback_events_total{event_type}`
- `ai_integration_handoff_total{reason, outcome}` — outcome ∈ `{resolved, return_to_bot, expired}`
- `ai_integration_handoff_pickup_duration_seconds` — histogram, drives the 15-min SLO

Every direction is replayable via Langfuse + OTel: a trace_id lets us reconstruct the full path (inbound call → outbound tools → write-back drafts → eventual handoff) across services.

### Failure posture summary

| Direction | Failure mode | Response |
| --- | --- | --- |
| Inbound sync | AI times out | Bot replies with canned "please retry" |
| Inbound async | Event unparseable | Dead-letter queue, alert on non-zero depth |
| Outbound read | Tool times out | Fail-open ([ADR-0006](0006-fail-open-for-auxiliary-systems.md)), disclaimer in answer |
| Write-back draft | Draft API rejects | Log, emit `ai.signal.writeback_rejected`, drop |
| Write-back event | RabbitMQ unavailable | Retry with backoff in-memory up to 60s, then drop + metric |
| Human handoff | Admin API unavailable | Queue locally, retry; user sees "handoff pending" longer than usual |

## Consequences

**Easier:**
- Four directions, four patterns — no ambiguity about "how should AI talk to X?"
- Write safety by construction: nothing AI produces mutates state without human-in-loop or explicit consumer action.
- Each direction is independently testable and observable.
- Human operators have a defined workflow that doesn't rely on ad-hoc Slack messages or direct DB edits.

**Harder:**
- Write-backs via drafts are slower than direct writes — we accept that trade.
- Admin queue requires operator staffing for the handoff SLO; operational overhead not present in "just the AI answers directly" architecture.
- Contract versioning across services is more work than a shared library would be. The independence of deploys is worth it.

## Alternatives considered

### Direct DB access for AI write-backs

Fastest to implement. Breaks [ADR-0002](0002-service-boundaries.md) service-ownership rule, defeats audit trail, and in practice becomes the place where AI bugs cause data-integrity incidents. **Rejected with prejudice.**

### Synchronous commands from AI to other services

"AI calls `POST /v1/bookings` directly." Tight coupling, unbounded blast radius on AI bugs, no human review. **Rejected.**

### Let AI write drafts directly to Postgres (same DB)

Would require cross-service schema coupling — `sportlegion_ai` reading/writing `sportlegion_booking.ai_drafts`. Explicitly forbidden by [ADR-0002](0002-service-boundaries.md). Drafts are written via the owning service's public API, full stop. **Rejected.**

### Agent-driven write tools (let the LLM decide to write)

Would violate [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) read-only tool posture and [ADR-0029](0029-ai-security-posture.md) injection defences. The drafts pattern preserves AI's ability to *propose* changes without letting it *make* changes. **Rejected.**

### Skip the handoff SLO for out-of-hours

Tempting — small team. But a user blocked by a safety-related handoff at midnight deserves an honest expectation-setting message, not silence. The queued-with-ETA UX is the minimum. **Rejected.**

### Single unified "AI integration bus" abstraction

A generic layer that wraps all four directions. Over-engineered; the four directions have genuinely different shapes (sync vs async, read vs write, machine vs human) that don't deserve a common abstraction. **Rejected.**
