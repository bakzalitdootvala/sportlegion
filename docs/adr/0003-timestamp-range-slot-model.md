# 0003. Model appointments as timestamp ranges, not calendar days

- **Status:** Proposed
- **Date:** 2026-04-02
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-02 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

A booking is a reservation of a trainer's time for a specific service. The system has two candidate representations:

1. **Calendar-day ranges** — `start_date` and `end_date` as `date`, combined with PostgreSQL `daterange`. Appointments are expressed in whole-day units.
2. **Timestamp ranges** — `start_at` and `end_at` as `timestamptz`, combined with PostgreSQL `tstzrange`. Appointments are expressed at minute-level resolution.

The difference matters because PostgreSQL's `EXCLUDE` constraint operates on one range type at a time and cannot mix them. Whichever we pick becomes an invariant of the booking schema.

A sport-facility appointment is bounded on both sides by minutes: "14:30–15:15, Bandra, trainer Meena, workout". A single trainer has multiple appointments per day. Back-to-back slots (15:15–16:00) must be representable without overlap. None of these properties fit a day-granular model — stretching the daterange approach to fit would require storing the time-of-day outside the range and reinventing overlap detection in application code, losing the invariant the database was offered to provide.

## Decision

Appointments are modelled as timestamp ranges. Concretely:

- `Booking.start_at` and `Booking.end_at` are `timestamptz`. All timestamps are stored in UTC; the display timezone comes from the `Location`.
- `Booking.end_at` is **exclusive** (half-open interval, `[)` notation). A booking with `start_at = 14:30` and `end_at = 15:15` does not overlap with one starting at `15:15`.
- Overlap detection uses `tstzrange(start_at, end_at, '[)')` inside a GiST-backed `EXCLUDE` constraint (see ADR-0004).
- `TimeOff.start_at` / `TimeOff.end_at` follow the same conventions, so availability calculation can treat bookings and time-off uniformly.

## Consequences

**Easier:**

- Minute-level slot resolution without any application-level overlap code. The exclusion constraint rejects conflicts atomically at insert.
- Back-to-back slots compose naturally: consecutive bookings that share a boundary do not collide under `[)` semantics.
- Time-zone correctness is free at the storage layer — UTC in, per-location rendering out — avoiding the class of bugs where "Paris 9am" silently becomes "Los Angeles 9am" after a round trip through the database.
- The same exclusion constraint works across daylight-saving transitions, because DST is a presentation concern; the underlying UTC instants are monotonic.

**Harder:**

- Every API layer must be explicit about timezones. A caller that sends `2026-04-22T15:00:00` without an offset is ambiguous, and the system rejects the request rather than guessing.
- Availability calculation has to reason about a combination of working hours, time-off windows, and existing bookings; it is not a simple day lookup. This complexity is isolated in `AvailabilityService` and covered by property-based tests via Hypothesis.

## Alternatives considered

### `date`-only booking (daterange exclusion)

Works for multi-day reservations like hotel stays or car rentals. It is the simplest representation when the unit of reservation is a day, and the exclusion constraint plus `daterange` is a well-trodden pattern. For appointments it forces every minute-level concern into application code, defeats half of the point of reaching for an exclusion constraint, and would eventually drift into a timestamp model anyway under the first "we need to book 30-minute slots" feature request.

### Integer slot indices

Represent availability as discrete `(trainer_id, day, slot_number)` tuples with a fixed slot duration (say, 15 minutes). Makes overlap detection trivial (`UNIQUE (trainer_id, day, slot_number)`), but forces every service to fit the slot granularity — a 45-minute workout becomes three rows, and a 50-minute training session becomes a problem. Rejected as too rigid for a real catalogue.

### Application-level overlap detection

Keep columns as `timestamptz` but check overlap in Python on insert. Removes the database-layer safety net and reintroduces race conditions under concurrency. The first time two clients click "book" simultaneously, one gets a double booking. Rejected: the invariant must be enforced where concurrency is serialised, which is the database.
