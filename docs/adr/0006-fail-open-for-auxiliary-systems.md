# 0006. Auxiliary systems fail open; the primary flow must never block on them

- **Status:** Proposed
- **Date:** 2026-04-03
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-03 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

A running SportLegion deployment depends on several systems with very different roles. Postgres holds the transactional truth — if it is unreachable, the booking service cannot fulfil its core promise and must return an error. But the bot also depends on Redis (FSM state, availability cache, rate-limit counters), a logging sidecar (interaction and audit writes), and in the AI case on Qdrant and the OpenAI API. Treating every dependency the same way — "if it's down, return 500" — conflates their blast radii.

A user asking the bot "show me services" does not need Redis to be healthy. A user's availability query does not need the rate limiter to be answering. An AI question should degrade to "I can't help right now" rather than hanging on a dead Qdrant. But the current implementation can, and in past projects has, propagated an auxiliary outage into a primary-flow outage by default — because the naive `try` / `except` is missing, or because a library raises on connection failure and the caller doesn't catch it.

The question is not whether to tolerate auxiliary failures, but which dependencies count as auxiliary, and what the corresponding fallback looks like.

## Decision

We classify each external dependency as **primary** or **auxiliary**, and require explicit fallback handling for the auxiliary category.

### Primary dependencies — fail closed

A call that fails here returns an error to the caller with a truthful status code (`500`, `502`, `503`). The system is genuinely unable to serve the request.

- **PostgreSQL** for any write or any read that must be consistent (availability check, booking creation, auth).
- **The JWT signing key** for auth-gated endpoints — if it's unreadable, we cannot safely authorise anything.

### Auxiliary dependencies — fail open

A call that fails here degrades the feature but does not fail the request. The caller receives the answer it came for; the side effect or acceleration that the auxiliary was meant to provide is silently skipped, and the failure is recorded as a log event and a Prometheus counter.

- **Redis as cache** (availability cache, RAG response cache). On failure the calling service recomputes the answer without caching. Latency goes up; correctness is unaffected.
- **Redis as rate-limit backend**. On failure the bucket check returns "allowed" rather than "denied". An unavailable rate limiter that refused all requests would trade a minor availability incident for a total outage — the wrong direction.
- **Redis as FSM storage (bot)**. On failure the bot falls back to in-process `MemoryStorage`. State is lost on restart, but the bot remains responsive during the incident. The fallback is logged prominently so no one mistakes it for the steady state.
- **Interaction-log writes (bot)**. A failure here must never block a user-visible response. The log write happens in a try-block whose catch branch logs the exception and moves on.
- **OpenAI and Qdrant in the AI service**. Each call is wrapped in a `pybreaker` circuit breaker with an explicit timeout. On open circuit the service returns a canned "I don't have an answer for that right now" response rather than propagating a 502 back to the bot.

### Contract with the rest of the system

Three rules hold for every auxiliary dependency:

1. **Explicit fallback branch.** The `except` block must produce a valid output for the caller — not re-raise, not return `None`. The fallback is as much a feature as the happy path.
2. **Observable degradation.** Every fall-open path emits a structured log entry with `event="fallback_<dependency>"` and increments a counter (`<service>_fallback_total{dependency=...}`). Silent fallbacks hide outages; observable fallbacks let alerting catch them.
3. **No silent correctness loss.** Auxiliary fallbacks are safe only when the auxiliary's job is acceleration or book-keeping, not correctness. Moving any constraint-critical behaviour (for example, "do not allow this booking") into an auxiliary system is a design error.

## Consequences

**Easier:**

- Real-world outages of Redis or OpenAI degrade features gracefully instead of producing an all-services-5xx front page. A Redis restart window becomes a latency blip, not an incident.
- Each dependency's blast radius is proportional to its role, not to where it happens to sit in the call graph.
- On-call runbooks can be short. "Redis degraded" maps to "latency up, coverage unaffected" rather than to "everything is on fire".

**Harder:**

- Every auxiliary call site has two paths — happy and fallback — and the fallback must be tested. Integration tests use a toxiproxy or equivalent to simulate dropped connections; unit tests cover the fallback branch directly.
- The monitoring surface is larger. Each fallback counter needs a dashboard panel and an alert threshold (for example, `rate(redis_fallback_total[5m]) > 0` warn, `> 10/s` critical).
- Judgement calls at the boundary. Is "rate limit exceeded" a correctness concern or a book-keeping one? We treat it as book-keeping (fail-open). A deployment where abuse is an active threat might reverse this choice; documenting it here makes the reversal a conscious decision rather than a library default.

## Alternatives considered

### Fail closed everywhere

Simplest implementation: if any dependency is unhealthy, return 503. Coupled availability — Redis goes down, the entire bot goes down. Rejected because it inverts the whole point of having an auxiliary system: a cache that can take the site down with it is worse than no cache.

### Fail open everywhere

The opposite error. Treating Postgres as best-effort means booking collisions, double-charges, lost data. Rejected because the transactional substrate has to be correct; graceful degradation on it is nonsense.

### Library-specific defaults

Let each client library decide. `httpx` raises on timeout; `redis-py` raises on connection refused; `pybreaker` swallows; `langchain` does its own thing. Doing nothing at the application layer produces an inconsistent experience and hides the classification decision. We require the classification to be explicit, even when the underlying library would make the right choice on its own.
