# 0067. Equipment and resource booking: courts, lanes, machines, rooms

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Booking a *class* (group/personal/mini-group format per [ADR-0062](0062-session-formats.md)) and booking a *resource* (a tennis court for an hour, a swimming lane Saturday morning, a CrossFit rack on Wednesday evening) are operationally and structurally different:

- A class booking ties a user to a `Service` + trainer at a slot.
- A resource booking ties a user to a *physical asset* at a slot, often without a trainer.

Conflating them produces awkward modelling: a court reservation has no trainer, a court has its own working hours, multiple users may share a tennis court (doubles), a swimming lane has explicit capacity (4 swimmers per lane is the industry standard for shared lanes).

[ADR-0062](0062-session-formats.md) introduces `SessionFormat.SELF_LED` for the access-without-trainer mode, deferring the resource modelling to here. This ADR fills it in.

## Decision

### Resource model

```sql
CREATE TABLE resource (
    id              UUID PRIMARY KEY,                -- UUIDv7
    code            TEXT NOT NULL,                   -- 'court_1', 'lane_3', 'rack_b', 'studio_a'; unique per location
    name_i18n       JSONB NOT NULL,
    location_id     UUID NOT NULL REFERENCES location (id),
    resource_kind   TEXT NOT NULL,                   -- closed enum: see below
    sport_id        UUID REFERENCES sport (id),      -- NULL = multi-sport (e.g. a multi-purpose court)
    sport_compatibility TEXT[],                      -- additional sport codes the resource supports (e.g. tennis court usable for badminton)
    capacity_max    INT NOT NULL DEFAULT 1,          -- N users sharing simultaneously (1 for racks, 4 for shared lanes, 4 for tennis court)
    quantity        INT NOT NULL DEFAULT 1,          -- N identical resource instances; for fungible resources see below
    is_fungible     BOOLEAN NOT NULL DEFAULT false,  -- true for "any free machine/rack/lane will do"
    requires_trainer BOOLEAN NOT NULL DEFAULT false, -- true for medically-supervised equipment (rare; e.g. cardiac rehab bike)
    setup_minutes   INT NOT NULL DEFAULT 0,          -- buffer before next booking (e.g. 10 min to clean reformer)
    teardown_minutes INT NOT NULL DEFAULT 0,         -- buffer after
    working_hours   JSONB,                            -- override location working hours; NULL = inherit
    active          BOOLEAN NOT NULL DEFAULT true,
    notes           TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (location_id, code)
);
CREATE INDEX ON resource (location_id, resource_kind) WHERE active = true;
```

#### `resource_kind` (closed enum)

`court` (tennis, basketball, squash, padel), `lane` (swimming, bowling), `rack` (squat rack, lifting platform), `machine` (specific equipment unit — reformer, treadmill, bike), `room` (private room — yoga private, meditation booth), `field` (football, rugby pitch), `ring` (boxing, MMA), `mat_area` (a numbered mat zone in a multi-mat studio), `cage` (climbing volume, trampoline cage), `simulator` (golf, F1).

Adding a kind requires an ADR amendment.

### Resource booking model

A new table — distinct from `booking` for class slots:

```sql
CREATE TABLE resource_booking (
    id                  UUID PRIMARY KEY,                -- UUIDv7
    user_id             UUID NOT NULL REFERENCES users (id),
    resource_id         UUID NOT NULL REFERENCES resource (id),
    resource_instance_idx SMALLINT,                       -- which of the N quantity (1..quantity); for fungible resources picked at confirm time
    sport_id            UUID NOT NULL REFERENCES sport (id),  -- what the user is doing (when resource is multi-sport)
    start_at            TIMESTAMPTZ NOT NULL,
    end_at              TIMESTAMPTZ NOT NULL,
    party_size          SMALLINT NOT NULL DEFAULT 1,    -- N participants sharing; <= resource.capacity_max
    status              TEXT NOT NULL,                   -- 'DRAFT' | 'HOLD' | 'CONFIRMED' | 'CANCELLED' | 'EXPIRED' | 'COMPLETED' | 'NO_SHOW'
    expires_at          TIMESTAMPTZ,                     -- HOLD-state countdown
    payment_id          UUID REFERENCES payment (id),
    membership_id       UUID REFERENCES membership (id), -- if covered by membership
    visit_mode          TEXT NOT NULL,                   -- 'drop_in' | 'membership_month' | 'membership_year' (ADR-0063)
    price_total         NUMERIC(12,2) NOT NULL,
    currency            CHAR(3) NOT NULL,
    notes               TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON resource_booking (resource_id, start_at);
CREATE INDEX ON resource_booking (user_id);
```

### Conflict detection

Same shape as [ADR-0004](0004-booking-conflict-detection.md), adapted to per-resource exclusion:

```sql
ALTER TABLE resource_booking
ADD CONSTRAINT resource_booking_no_overlap
EXCLUDE USING gist (
    resource_id WITH =,
    resource_instance_idx WITH =,
    tstzrange(start_at - (
        SELECT setup_minutes FROM resource WHERE id = resource_id
    ) * interval '1 minute', end_at + (
        SELECT teardown_minutes FROM resource WHERE id = resource_id
    ) * interval '1 minute', '[)') WITH &&
)
WHERE (status IN ('CONFIRMED') OR (status = 'HOLD' AND expires_at > now()));
```

Note: PostgreSQL `EXCLUDE` doesn't permit subqueries in the constraint expression directly. Real implementation uses a generated column for the buffered range:

```sql
ALTER TABLE resource_booking
    ADD COLUMN buffered_range tstzrange GENERATED ALWAYS AS (
        tstzrange(start_at, end_at, '[)')
    ) STORED;
-- Buffer applied at write-time in application logic that reads resource.setup_minutes / teardown_minutes:
-- effective_start = start_at - resource.setup_minutes
-- effective_end = end_at + resource.teardown_minutes
-- and stored as buffered_range.
```

The exclusion constraint then uses `buffered_range`. Implementation detail; the *invariant* is that two CONFIRMED bookings on the same resource instance can't overlap, including setup/teardown buffer.

### Shared-capacity resources (lanes, courts with `capacity_max > 1`)

A swimming lane with `capacity_max = 4` allows up to 4 simultaneous bookings. The exclusion constraint above doesn't fit — we want overlap *up to* a count.

For `resource.capacity_max > 1` the model uses a `class_instance`-style approach (per [ADR-0066](0066-class-capacity-waitlist-skill-levels.md)):

```sql
CREATE TABLE resource_slot (
    id              UUID PRIMARY KEY,
    resource_id     UUID NOT NULL REFERENCES resource (id),
    resource_instance_idx SMALLINT NOT NULL,
    start_at        TIMESTAMPTZ NOT NULL,
    end_at          TIMESTAMPTZ NOT NULL,
    confirmed_count INT NOT NULL DEFAULT 0,
    capacity_max    INT NOT NULL,
    UNIQUE (resource_id, resource_instance_idx, start_at)
);

ALTER TABLE resource_booking
    ADD COLUMN resource_slot_id UUID REFERENCES resource_slot (id);
```

For shared-capacity resources, resource_booking links to a `resource_slot` and uses the same atomic-increment pattern as class capacity. For exclusive resources (`capacity_max = 1`), `resource_slot_id` is NULL and the exclusion constraint applies.

### Fungible resources

Fungible: "any free squat rack will do" — gym has 6 racks, user doesn't care which one. Booking flow:

1. User requests "squat rack at 18:00 for 60 min".
2. Backend finds *any* `resource_instance_idx` from the 6-rack pool that's free.
3. Confirms with that idx; user sees "Rack 4" in confirmation but didn't pick it.

If a specific rack matters (rare — usually for accessibility, equipment quirks), user picks explicitly via UI.

### Working-hours awareness

A resource may have its own working hours (a glass-walled studio open 6am-10pm even though the gym is 24h). `Resource.working_hours` overrides location default.

Availability calculation on booking attempt:

1. Check resource is `active = true`.
2. Check requested window falls in resource's working hours.
3. Check no conflicts with confirmed bookings (per exclusion constraint or capacity counter).
4. Check no scheduled `class_instance` ([ADR-0066](0066-class-capacity-waitlist-skill-levels.md)) on the same resource at the same time. Reformer studio "Studio A" is shared between scheduled Pilates classes and self-led Reformer slots — they exclude each other.

Step 4 introduces a coupling: a `Service` row may have an associated `default_resource_id` so that a class instance using "Studio A" reserves Studio A for that block.

### Pricing

Resource bookings price per the same [ADR-0009](0009-pricing-model.md) primitive — a `Service` row with `format_code = self_led` references a `default_resource_id`, and `FacilitySessionPrice` carries the per-hour or per-session price. Drop-in pricing is the row's `base_price`. Membership coverage applies if the membership's `included_session_formats` includes `self_led`.

Hourly vs flat:

- `Service.duration_minutes` defines the slot length (60 default per [ADR-0062](0062-session-formats.md)).
- For per-hour pricing of variable-length slots ("court for 1.5h"), `Service` has a separate `service_unit_minutes` (e.g. 60) and `price_per_unit` model. Flat is the default; hourly is an override flag (`is_priced_hourly BOOLEAN DEFAULT false` on `Service`).

### AI integration

Read-only tools per [ADR-0026](0026-tool-calling-scope-and-injection-defense.md):

```python
list_resources_at_location(location_id, sport_code?, resource_kind?) -> list[ResourceSummary]
find_resource_availability(resource_id, window_start, window_end, duration_minutes) -> list[FreeWindow]
find_any_resource_for_sport(sport_code, location_id, window) -> list[ResourceFreeWindow]
get_resource_schedule(resource_id, date) -> ResourceSchedule
```

Skills:

- `book_resource_self_led` (new skill) — composed of finding availability + drafting a `resource_booking` (always draft, user confirms — [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) write-discipline preserved).
- `find_court_for_partner_match` — "I want to play tennis with someone Saturday afternoon, find me a court" — composes `find_resource_availability` + cross-references with the partner's profile.

### Cancellation and no-show

- `cancellation_deadline_minutes` per `Service` (same as classes per [ADR-0066](0066-class-capacity-waitlist-skill-levels.md)).
- No-show on a court reservation: `status = NO_SHOW`. Penalty per `Service`-level policy (free for occasional no-show, late-fee for repeats — admin-configurable but not modelled here at first; punishment escalation is Phase B).
- Trainer-required resources (rare) inherit class-cancellation logic.

### Observability

- `resource_utilisation_ratio{resource_kind, location_id}` — histogram of `booked_minutes / available_minutes` per resource per day. Surfaces under- and over-utilised assets.
- `resource_booking_total{resource_kind, location_id, visit_mode}` — counter.
- `resource_no_show_total{resource_kind}` — counter.
- `resource_buffer_violation_total` — counter; should be 0 (the exclusion constraint should prevent violations); non-zero indicates an application path that bypassed the constraint.

## Consequences

**Easier:**
- Self-led access (squash courts, swim lanes, rack reservations, private rooms) is first-class — not a hack on top of class booking.
- Conflict detection extends [ADR-0004](0004-booking-conflict-detection.md) cleanly with the same exclusion-constraint discipline.
- Pricing reuses [ADR-0009](0009-pricing-model.md) without duplication.
- AI tools have a clean separation: `book_class` vs `book_resource_self_led`.

**Harder:**
- Two booking tables (`booking`, `resource_booking`) with similar shapes — risk of code duplication. Mitigated with a small shared abstraction in the application layer; the DB tables stay separate for clarity.
- Setup/teardown buffer logic via generated column has a non-trivial migration shape.
- Shared-capacity resources (`resource_slot` + counter) duplicate the class-capacity pattern from [ADR-0066](0066-class-capacity-waitlist-skill-levels.md). The duplication is intentional — the operational meaning differs even if the data shape is similar.
- Coupling between resource booking and class instances when a `Service` reserves a resource (Studio A used by both scheduled Pilates and self-led Reformer).

## Alternatives considered

### Reuse `booking` table for resources

Add nullable `resource_id` and "trainer-less booking is a resource booking." Schema simpler at first, semantics murky over time. Cancellation rules diverge, AI tool dispatch becomes branchy, analytics queries grow conditional. Two tables with shared application abstractions read better long-term. **Rejected.**

### Generic "ScheduledItem" interface covering classes + resources

The OO-modelling temptation. Loses query-clarity at the SQL level (every join needs a type discriminator), and the abstractions diverge over time anyway. **Rejected.**

### Skip resources entirely; only support trainer-led classes

Most modern gym revenue includes lane/court/rack reservations. Skipping is a major product gap. **Rejected.**

### Treat shared lanes as N independent resource instances

A 6-lane pool as 6 resources (lane_1..lane_6). Tempting; loses `capacity_max > 1` per lane (4 swimmers per lane is *the* shared-lane convention). The `resource_slot` + counter shape is more honest. **Rejected.**

### Use third-party booking system (BookSet / SimplyBook.me) for resources

Vendor lock, cross-system reconciliation pain (resource bookings not visible to our pricing / membership / analytics). Inconsistent with self-hosted posture. **Rejected.**
