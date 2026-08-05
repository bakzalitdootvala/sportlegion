# 0004. Booking conflict detection via PostgreSQL exclusion constraint

- **Status:** Proposed
- **Date:** 2026-04-02
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-02 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Two clients trying to book the same 14:30–15:15 slot with the same trainer at the same moment must not both succeed. The naive implementation — "check availability in application code, then insert" — has a well-known race window between the check and the insert. Under concurrent load this window is small but real; the first real double booking is a matter of luck rather than "if".

The options for serialising this decision are:

1. A distributed lock per trainer (Redis or advisory lock).
2. Pessimistic row-level locking (`SELECT FOR UPDATE`) inside a transaction.
3. A database-level constraint that refuses overlapping rows atomically.

Each pushes the concurrency story into a different layer. Option 3 is the only one where the guarantee survives a bug in application code.

## Decision

Booking conflicts are prevented by a PostgreSQL `EXCLUDE` constraint on the `bookings` table, backed by a GiST index:

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;

ALTER TABLE bookings
ADD CONSTRAINT no_overlap EXCLUDE USING gist (
  trainer_id WITH =,
  tstzrange(start_at, end_at, '[)') WITH &&
) WHERE (
  status = 'CONFIRMED'
  OR (status = 'HOLD' AND expires_at > now())
);
```

A new booking that would overlap an existing confirmed booking, or an existing unexpired hold, for the same trainer is rejected by the database with an `IntegrityError`. Application code catches this specific error and returns `409 Conflict` with an RFC 7807 problem document.

### The `now()` gotcha

PostgreSQL requires every expression in an exclusion constraint's `WHERE` clause to be `IMMUTABLE`. `now()` is `STABLE`, not immutable — it cannot appear there. That means the constraint **cannot by itself drop an expired hold** from its coverage. A hold that expired in the past is still visible to the constraint until the row's `status` changes.

This is not a defect, but it is a subtlety. The system addresses it with two mechanisms running in parallel:

1. **A Celery Beat job every 60 seconds** runs `expire_holds()`, which sweeps `status = 'HOLD' AND expires_at < now()` and transitions those rows to `EXPIRED`. Once the status changes, they drop out of the exclusion constraint's `WHERE` filter and the slot becomes bookable again.
2. **Booking creation pre-checks `expires_at`** as part of availability calculation. If a client tries to book a slot where the only blocker is an expired hold, the availability service treats the slot as free and proceeds — the exclusion constraint will accept the new row regardless of the stale expired hold sitting alongside.

The gap between "hold expires at T" and "Celery job runs at T+Δ" (Δ ≤ 60 seconds) is the only window where the constraint may look more restrictive than it should. That window is covered by the availability service's own check, so the user never sees it.

## Consequences

**Easier:**

- Concurrency is handled by Postgres. No distributed lock, no row-level `SELECT FOR UPDATE`, no application-managed mutex.
- The invariant is co-located with the schema. Anyone reading the DDL sees the guarantee, and it survives ORM refactors.
- Any retry pattern (network flake, client double-click) is safe: a duplicate insert is rejected with a consistent error rather than becoming a silent duplicate.

**Harder:**

- Requires the `btree_gist` extension, which must be present on every Postgres environment. Declared in the Alembic baseline migration and in the Patroni bootstrap configuration.
- The `WHERE` clause cannot reference `now()`, which adds the operational requirement of the expire-holds Celery job. That job is itself covered by a health-check alert (no run in 120 seconds → warning).
- `IntegrityError` is a generic exception; the application layer must introspect the constraint name to distinguish booking overlap from other constraint violations. This parsing is encapsulated in a small helper in `sportlegion_booking.app.api.exceptions`.

## Alternatives considered

### Advisory locks or Redis locks per trainer

Appealing because of familiarity, but reintroduces a new failure mode: the lock service. If Redis hiccups, either booking availability hiccups with it (coupling), or the lock is bypassed (race condition returns). The database already has concurrency primitives; adding another is a Rube Goldberg setup.

### `SELECT FOR UPDATE` on a per-trainer row

Works, but requires every booking creation to take a transactional lock on one of 30+ trainer rows. Under heavy concurrency on one popular trainer, writes queue behind that lock and latency spikes. The exclusion constraint is essentially the same contract expressed as a relationship rather than a lock: two transactions that don't actually collide never wait for each other.

### Prevent conflicts only in application code

Already covered: a documented race condition with lucky-so-far behaviour. Rejected.
