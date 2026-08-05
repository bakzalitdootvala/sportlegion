# 0005. Idempotency via SHA-256-hashed Idempotency-Key headers

- **Status:** Proposed
- **Date:** 2026-04-02
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-02 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Mobile networks drop. Clients retry. Payment buttons get double-clicked. Any `POST` that creates a billable side effect must tolerate being called twice with the same intent and produce the same outcome, not two charges.

The industry-standard approach — popularised by Stripe — is the `Idempotency-Key` request header. The client generates a unique value per logical intent; the server remembers the first outcome keyed by that value and replays it for subsequent identical requests.

The implementation questions are:

- Which endpoints require idempotency keys?
- How is the key persisted — in Redis with a TTL, or in the transactional database alongside the resource it protects?
- Is the raw key stored, or a hash?

## Decision

Every `POST` that mutates payment state or creates a booking that leads to one accepts an `Idempotency-Key` header. The server:

1. Hashes the header value with SHA-256, storing the hex digest (64 characters) in a unique-indexed column on the affected resource — for example, `Payment.idempotency_key`.
2. Treats the hashed key as part of the row's natural key. A second request with the same header observes the existing row's outcome and returns the same response with `200 OK` (for the replay) or `201 Created` on the original call.
3. Rejects requests with a malformed or empty key header with `400 Bad Request` on endpoints that require it.

The choice to hash rather than store the raw key is defensive: the client's key may itself be sensitive (some clients derive it from user identifiers or session state), and the server has no need to see the original value after it has been committed.

Endpoints that currently require a key:

- `POST /v1/bookings/{id}/hold` — creates a `Payment` row.
- `POST /v1/payments/{id}/confirm` — advances payment state.
- `POST /v1/payments/{id}/mock_succeed` — the MVP short-circuit for provider webhooks, for parity.

Read endpoints and state transitions without external side effects (a simple `PATCH /v1/me`) do not require the header — HTTP semantics already make them safe to retry.

## Consequences

**Easier:**

- Client retry logic is trivial: generate a UUID, set the header, retry on any 5xx or network error. The server guarantees at-most-once semantics for the billable effect regardless of how many times the request is received.
- A double-click on a web frontend's "Pay" button or a duplicated mobile push produces one payment, not two.
- The mechanism composes with the payment provider's own idempotency: we can pass the same key (or a derived one) through to Stripe/Razorpay/Cashfree, and the two layers reinforce each other.

**Harder:**

- Clients must generate a fresh key per logical intent, not per request. Reusing a key across two genuinely different intents (two different bookings, same user) collides — the second request returns the first's outcome. This is documented in the API reference and enforced through a short `README` section for SDK consumers.
- The uniqueness constraint lives per-resource (one column on `Payment`), not globally. Two different resources with structurally unrelated operations can share a key without interference, but this is a convention rather than a system-wide guarantee.

## Alternatives considered

### Store raw keys in Redis with a TTL

Simple, but drops the idempotency guarantee the moment Redis evicts the key. In our configuration Redis is an ephemeral cache, not a source of truth — storing correctness-critical state there would invert its role. Also: once the first payment has cleared, the replay guarantee is useful for *days*, not minutes.

### Store keys in a separate idempotency table shared across resources

More composable, and matches the Stripe internal model. For three endpoints that each own their own resource, it is overhead. If a fourth endpoint appears that genuinely shares idempotency semantics with an existing one, the upgrade path is a one-migration refactor.

### Store the raw `Idempotency-Key` value

Simpler to debug. The trade-off is that a database leak exposes whatever the client put in the header — potentially correlatable to other systems. Hashing is a one-line change that removes that risk with no downside other than an extra unhash step during investigation (which mostly means *not* being able to read keys, which is the point).
