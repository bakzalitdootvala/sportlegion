# 0008. Timing and TTL constants

- **Status:** Proposed
- **Date:** 2026-04-06
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-06 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Several timing constants govern user-visible behaviour: how long a hold survives before expiring, how stale the availability cache is allowed to be, how often the expire-holds job runs. These numbers do not seem important when each is first introduced, but collectively they determine the shape of the user experience and define what "eventually consistent" means in practice.

The risk of letting each constant be defined inline at its point of use is that reviewers have no place to compare them against each other. A 15-minute hold and a 60-second availability cache are internally consistent — a user who sees a slot as free will be able to hold it. A 15-minute hold with a 5-minute availability cache would not be — the cache can show a slot as free up to five minutes after a hold begins, leading to a hold-then-conflict race.

This ADR collects the constants, records their chosen values, states the relationships between them, and names the config key for each.

## Decision

The canonical list of timing constants. Values are defaults in `SportlegionBookingSettings` (or the relevant service's settings class) and overridable via environment variables.

| Constant | Value | Config key | Role |
| --- | --- | --- | --- |
| Booking hold TTL | 15 minutes | `BOOKING_HOLD_EXPIRY_MINUTES` | Time a `HOLD` row is honoured before the expire-holds job transitions it to `EXPIRED`. The window for the user to complete payment. |
| Expire-holds job interval | 60 seconds | `CELERY_BEAT_EXPIRE_HOLDS_INTERVAL_SECONDS` | Celery Beat job that sweeps expired holds. Also bounds the worst-case lag between "hold expired" and "slot visible as free". |
| Availability cache TTL | 60 seconds | `AVAILABILITY_CACHE_TTL_SECONDS` | Redis TTL on cached `get_unavailable_intervals(trainer_id, month)`. Matched to the expire-holds interval so that an expired hold is never hidden by the cache for longer than the hold's own staleness. |
| FSM state TTL (bot) | 30 minutes | `BOT_FSM_STATE_TTL_SECONDS` | Redis TTL on Telegram FSM state. An inactive conversation is abandoned rather than held forever. |
| JWT access token lifetime | 15 minutes | `AUTH_ACCESS_TOKEN_TTL_MINUTES` | Short enough that a leaked token has a narrow window; long enough that clients refresh at most every 15 minutes. |
| JWT refresh token lifetime | 30 days | `AUTH_REFRESH_TOKEN_TTL_DAYS` | Standard for session longevity; rotated on every use, with reuse detection (see ADR-0014). |
| RAG response cache TTL | 24 hours | `RAG_CACHE_TTL_SECONDS` | A given normalised question produces a stable answer for a day; past that, the underlying catalogue may have changed. |
| Redis socket timeouts | 2 seconds | `REDIS_SOCKET_TIMEOUT_SECONDS` | Bounded so a hung Redis instance cannot block a request path for long; auxiliary calls fall open (see ADR-0006). |
| httpx client timeout (service-to-service) | 5 seconds | `INTERNAL_HTTP_TIMEOUT_SECONDS` | Bounded synchronous call between `sportlegion_bot` and `sportlegion_booking` or `sportlegion_booking` and `sportlegion_ai`. |
| Circuit breaker failure threshold | 5 consecutive failures | `PYBREAKER_FAILURE_THRESHOLD` | Used on OpenAI, Qdrant, and payment provider clients. |
| Circuit breaker reset timeout | 60 seconds | `PYBREAKER_RESET_TIMEOUT_SECONDS` | Half-open probe interval after the breaker opens. |

### Relationships that must hold

Two of these constants are load-bearing together; violating the relationship is a bug.

1. **`AVAILABILITY_CACHE_TTL_SECONDS` ≤ `CELERY_BEAT_EXPIRE_HOLDS_INTERVAL_SECONDS`.** If the availability cache outlives the expire-holds sweep, a hold that expired can still be cached as "unavailable" beyond the window the expire job operates in. The cache would then show a slot as busy when the database considers it free.
2. **`BOOKING_HOLD_EXPIRY_MINUTES` ≥ the maximum realistic checkout latency.** A hold shorter than the time a user needs to complete an external payment flow produces frustrating conflicts. 15 minutes accommodates Stripe/Razorpay/Cashfree redirect flows with room for network friction.

Both relationships are covered by property-based tests that generate random timing values and assert the invariant holds.

### Tuning philosophy

These defaults are **calibrated to the reference deployment**, not load-tested against real production traffic. Once the system sees sustained load, two of the values are prime candidates for review:

- **Availability cache TTL.** Higher TTL means fewer Postgres queries but staler answers. Under real traffic, this trades visibly against booking conflict rate.
- **Expire-holds interval.** Shorter interval means stale holds clear faster at the cost of more Postgres writes. 60 seconds is a defensible default; 15 seconds or 5 minutes are both plausible under different loads.

Changes to either constant go through an ADR update rather than a silent config change. The invariants above must be re-verified on the new values.

## Consequences

**Easier:**

- A new contributor trying to understand "how does a hold interact with the cache?" reads this table rather than reading four services.
- Tuning is a config change, not a code change. Every constant is a single environment variable.
- The invariant relationships are explicit, making "can we raise the cache TTL?" a conversation with a concrete answer.

**Harder:**

- The list must be kept in sync as new timing constants are introduced. A new `NOTIFICATION_REMINDER_LEAD_TIME` that lives only in one service without an entry here is a documentation drift.
- Some constants affect user-visible experience; changing them requires at least a brief smoke in staging before landing. "Just make it longer" is not safe even for apparently cosmetic values.

## Alternatives considered

### Inline constants at the call site

The path of least resistance. Works until two constants drift apart and produce a subtle bug. Rejected for anything that crosses a subsystem boundary.

### A single `constants.py` module

Works, but misses the point: the ADR captures the *relationships*, not the values. A `constants.py` without this ADR would enumerate values without explaining why they are what they are.

### Tune by load test, not by default

Appealing but not applicable at the reference deployment's scale. There is no representative traffic to tune against. The defaults here are the starting point a real load test would revise, not replace.
