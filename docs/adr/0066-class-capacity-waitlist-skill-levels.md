# 0066. Class capacity, waitlist, skill levels

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Group and mini-group session formats ([ADR-0062](0062-session-formats.md)) carry a structural concern that 1:1 bookings don't have: **multi-participant slots**. A 25-mat yoga studio fills up; a popular CrossFit class hits cap; a beginner judo class can't accept an advanced practitioner mid-stream. The 1:1 booking model handles none of this.

Three intertwined mechanisms are needed:

1. **Capacity enforcement** — atomic guarantee that a confirmed booking respects `Service.capacity_max` even under concurrent booking attempts.
2. **Waitlist** — when capacity is hit, customers join a queue; cancellations promote in order; promotions notify and confirm with a TTL.
3. **Skill levels** — a Service may target "intermediate climbers" or "beginner judo"; the system surfaces this and (depending on policy) blocks unqualified registrations.

Each can be done separately; they share enough domain coupling that a single ADR is cleaner.

[ADR-0004](0004-booking-conflict-detection.md) gives us PostgreSQL exclusion constraints for *non-overlapping* bookings (1:1). Group bookings are not non-overlapping — they intentionally co-occupy a slot. The constraint shape changes; the discipline (DB-level invariant, application observes IntegrityError) remains.

## Decision

### Capacity model

`Service` already carries (per [ADR-0062](0062-session-formats.md)):

```sql
ALTER TABLE service
    ADD COLUMN capacity_min INT NOT NULL DEFAULT 1,
    ADD COLUMN capacity_max INT NOT NULL,
    ADD COLUMN capacity_default INT NOT NULL;
```

Bookings against group/mini-group services are written with the same `Booking` shape as 1:1, distinguished by the `Service.format_code`. Multiple confirmed `Booking` rows can share `(trainer_id, start_at, end_at)` for group formats — that's the point.

#### Capacity enforcement: trigger + materialised count

The PostgreSQL exclusion constraint approach from [ADR-0004](0004-booking-conflict-detection.md) was based on non-overlap. For group bookings we need a different shape: enforce that **count of confirmed bookings within a class instance** ≤ `capacity_max`.

Approach: a `class_instance` row representing each scheduled class run, with an atomic counter:

```sql
CREATE TABLE class_instance (
    id              UUID PRIMARY KEY,                -- UUIDv7
    service_id      UUID NOT NULL REFERENCES service (id),
    trainer_id      UUID NOT NULL REFERENCES trainer (id),
    location_id     UUID NOT NULL REFERENCES location (id),
    start_at        TIMESTAMPTZ NOT NULL,
    end_at          TIMESTAMPTZ NOT NULL,
    capacity_max    INT NOT NULL,                    -- copied from service.capacity_max at creation; allows per-instance override
    confirmed_count INT NOT NULL DEFAULT 0,
    waitlist_count  INT NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'scheduled',  -- 'scheduled' | 'in_progress' | 'completed' | 'cancelled'
    skill_level     TEXT,                            -- 'beginner' | 'intermediate' | 'advanced' | 'open'; copied from service default, override per instance
    cancel_threshold_min_attendees INT,              -- if confirmed_count < this 24h before, trainer can cancel; NULL = no auto-cancel
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (trainer_id, start_at)                    -- one trainer can't run two parallel classes
);
CREATE INDEX ON class_instance (service_id, start_at);
CREATE INDEX ON class_instance (location_id, start_at);
```

`Booking` for a group session references `class_instance_id`:

```sql
ALTER TABLE booking
    ADD COLUMN class_instance_id UUID REFERENCES class_instance (id);
```

For 1:1 bookings, `class_instance_id` is NULL. For group/mini-group bookings, it's required (CHECK enforced).

#### Atomic increment-on-confirm

Booking confirmation flow for a group class:

```sql
-- Single UPDATE acts as both "is there capacity?" and "claim it":
UPDATE class_instance
SET confirmed_count = confirmed_count + 1
WHERE id = $1
  AND confirmed_count < capacity_max
  AND status = 'scheduled'
RETURNING id;
```

If zero rows return → "class is full" → application offers waitlist join. If one row returns → race-safe, bookable, proceed with `Booking` insert in the same transaction.

This is the same pattern as the membership visit-counter increment in [ADR-0063](0063-visit-and-membership-pricing.md). Atomic counter via WHERE-clause, no advisory locks needed.

#### Decrement on cancellation

```sql
UPDATE class_instance
SET confirmed_count = confirmed_count - 1
WHERE id = $1 AND confirmed_count > 0;
```

Triggers waitlist promotion (next section).

### Waitlist

```sql
CREATE TABLE waitlist_entry (
    id                  UUID PRIMARY KEY,                -- UUIDv7
    class_instance_id   UUID NOT NULL REFERENCES class_instance (id) ON DELETE CASCADE,
    user_id             UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    joined_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    position            INT NOT NULL,                    -- 1 = next to be promoted
    status              TEXT NOT NULL DEFAULT 'queued',  -- 'queued' | 'promoted' | 'expired' | 'cancelled' | 'rejected'
    promotion_offered_at TIMESTAMPTZ,                    -- when user got "spot is yours" notification
    promotion_expires_at TIMESTAMPTZ,                    -- TTL; 30 minutes default
    notes               TEXT,
    UNIQUE (class_instance_id, user_id) WHERE status IN ('queued', 'promoted')
);
CREATE INDEX ON waitlist_entry (class_instance_id, position) WHERE status = 'queued';
```

#### Promotion flow

When `confirmed_count` drops below `capacity_max`:

1. `SELECT * FROM waitlist_entry WHERE class_instance_id = ? AND status = 'queued' ORDER BY position LIMIT 1 FOR UPDATE`.
2. Update entry: `status = 'promoted', promotion_offered_at = now(), promotion_expires_at = now() + interval '30 minutes'`.
3. Send notification (push / Telegram / SMS — uses messenger ingress per [ADR-0057](0057-multi-messenger-ingress.md)).
4. User has 30 minutes (configurable per `Service`) to confirm.
5. If they confirm: standard booking flow with `class_instance_id`. Atomic check that `confirmed_count < capacity_max` (in case another waitlist promotion ran in parallel).
6. If they don't confirm by `promotion_expires_at`: `status = 'expired'`, scheduled job promotes the next person.
7. If they decline explicitly: `status = 'rejected'`, immediately promote next.

Promotion-expiry handling is a Celery Beat job ([ADR-0017](0017-rabbitmq-event-bus.md)) running every 60 seconds. Same pattern as expire-holds in [ADR-0008](0008-timing-and-ttl-constants.md).

#### Position management

- `position` is dense-ordered when a user joins (`SELECT COALESCE(MAX(position), 0) + 1`).
- When a user cancels their waitlist (status → `'cancelled'`), positions of later entries are NOT compacted in real time — gaps are tolerated. Rationale: compaction across ten thousand entries on every cancellation is a hot-write antipattern; the next promotion always picks `MIN(position) WHERE status = 'queued'`, so gaps are functionally invisible.
- Background job nightly compacts positions per class instance for clean admin views.

#### Waitlist limits

- `Service.waitlist_max INT` — caps how big the waitlist can grow. Default: `capacity_max × 2`. Beyond the cap, "join waitlist" is disabled in UI; user sees "fully booked, no waitlist available."
- `Service.waitlist_close_minutes_before_start INT NOT NULL DEFAULT 60` — waitlist closes 60 minutes before class start; promotions stop, queue is purged. Late-arrival churn is operationally too expensive to support past this window.

### Skill levels

`Service.skill_level TEXT NOT NULL` — closed enum: `'beginner' | 'intermediate' | 'advanced' | 'elite' | 'open'`.

`'open'` = the class admits any level. Default for general fitness, drop-in classes. Specific sport-skill classes (intermediate climbing, advanced BJJ) carry an explicit non-open level.

#### Enforcement

Booking against a class with `skill_level != 'open'` checks the user's recorded skill level for that sport:

```sql
CREATE TABLE user_sport_skill (
    user_id     UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    sport_id    UUID NOT NULL REFERENCES sport (id),
    skill_level TEXT NOT NULL,                       -- 'beginner' | 'intermediate' | 'advanced' | 'elite'
    self_reported BOOLEAN NOT NULL DEFAULT true,
    verified_by_trainer_user_id UUID REFERENCES users (id),
    verified_at TIMESTAMPTZ,
    notes       TEXT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, sport_id)
);
```

A row may be self-reported (user picks their own level) or verified by a trainer (mandatory for `'advanced'` and `'elite'` in safety-tier-3 sports per [ADR-0061](0061-sport-catalog.md) — boxing, weightlifting, contact martial arts).

#### Booking-time skill check

```python
def can_book_class(user, class_instance) -> CanBookResult:
    if class_instance.skill_level == "open":
        return CanBookResult.ok()
    user_skill = user_sport_skill_for(user.id, class_instance.service.sport_id)
    if user_skill is None:
        return CanBookResult.requires_skill_declaration()
    if level_rank(user_skill.skill_level) < level_rank(class_instance.skill_level):
        return CanBookResult.skill_too_low(required=class_instance.skill_level)
    if class_instance.service.sport.medical_attention_tier == 3 and not user_skill.verified_by_trainer_user_id:
        return CanBookResult.requires_trainer_verification()
    return CanBookResult.ok()
```

Three blocking outcomes:
- **`requires_skill_declaration`** — UI prompts "what's your level?" (self-report flow); user picks → row created → re-attempt booking.
- **`skill_too_low`** — UI shows "this class requires intermediate; you're at beginner. Here are beginner-level alternatives."
- **`requires_trainer_verification`** — UI shows "this class requires trainer-verified skill. Complete a verification session first." Books a verification session if the trainer has openings.

#### Self-reporting honesty

A real concern in fitness — users misjudge or inflate. Mitigations:
- Trainers (in their interface) can **revoke or downgrade** a user's skill level after observing a session. UI surfaces "Maria adjusted your level to Beginner after your session" with notes — gentle, transparent.
- Tier-3 sports (combat, oly lifting) **require trainer verification** for advanced/elite — self-report doesn't cut it. Enforced by the blocking outcome above.
- Skill-level decay: an `updated_at` older than 12 months and no recent bookings in that sport prompts "is your level still current?" on next interaction. Doesn't auto-downgrade.

### AI integration

Read-only tools per [ADR-0026](0026-tool-calling-scope-and-injection-defense.md):

```python
get_class_instance_availability(class_instance_id) -> AvailabilitySummary
# returns: { confirmed_count, capacity_max, waitlist_count, status, can_user_join_waitlist }

get_user_skill_level(user_id, sport_code) -> SkillLevelSummary | None

list_alternatives_at_lower_skill(user_id, class_instance_id) -> list[ClassInstanceSummary]
```

Skills (per [ADR-0052](0052-ai-skills-above-tools.md)):

- `find_class_with_capacity` (extension of `find_next_available_slot`) — filters out full classes, optionally suggests waitlist join when desired class is full.
- `verify_skill_level_match` (new) — pre-flight check before booking; returns reason + alternatives if blocked.

AI never auto-promotes from waitlist or auto-changes skill level. Both are user-explicit actions.

### Cancellation policies

Per `Service`:

- `cancellation_deadline_minutes INT NOT NULL DEFAULT 720` — cancel ≥ 12h before class without penalty. Inside the window: visit "burns" if covered by capped membership ([ADR-0063](0063-visit-and-membership-pricing.md)); refund logic per [ADR-0015](0015-payment-provider-abstraction.md) and [ADR-0068](0068-subscription-billing.md) for drop-in.
- `late_cancel_fee_amount NUMERIC` and `late_cancel_fee_currency CHAR(3)` — optional fee. Default: NULL (no fee).

Trainer-side cancellations (sickness, low attendance):

- Trainer cancels via admin UI. All confirmed bookings notified.
- If cancellation occurs ≥ 24h before, refunds / visit-credit-restoration automatic.
- Inside 24h: same refund rules; users are notified with apology + alternatives.
- `cancel_threshold_min_attendees`: if `confirmed_count < threshold` 24h before start, trainer can no-penalty-cancel ("class needs at least 4 attendees").

### Observability

- `class_instance_capacity_utilisation_ratio{service_code, location_id}` — histogram of `confirmed_count / capacity_max` at class start.
- `waitlist_join_total{service_code}` — counter.
- `waitlist_promotion_total{outcome}` — counter; outcome ∈ `{confirmed, expired, declined}`.
- `waitlist_promotion_response_seconds` — histogram; how fast users respond to promotion (UX signal).
- `skill_check_block_total{block_reason}` — counter; surfaces friction points.
- `class_cancelled_total{cancelled_by, reason}` — counter; cancelled_by ∈ `{customer, trainer, admin, low_attendance}`.

## Consequences

**Easier:**
- Capacity is enforced atomically at the database — no race conditions on a popular class.
- Waitlist gives a graceful UX for fully-booked classes and increases revenue (waitlist promotions = late-cancellation recovery).
- Skill-level structure protects users from over-their-head classes in safety-tier-3 sports without becoming gatekeeper-y for beginner-friendly content.
- AI Skills can integrate alternatives and waitlist suggestions naturally.

**Harder:**
- Two atomic-counter patterns (membership visits + class capacity) need careful concurrent-test coverage.
- Waitlist promotion + 30-min TTL adds a Celery scheduled job; another moving piece.
- Trainer-managed skill verification adds workflow complexity to coach-side admin.
- Position-management gaps after cancellation are intentional but counterintuitive — admin UX should explain.

## Alternatives considered

### "Just allow over-booking and sort it out at class time"

The "first 25 people who show up get the mat" model. Rejected because: (a) bad UX for users who travel and arrive expecting a spot, (b) prevents revenue capture from waitlist promotions, (c) operator nightmare for capped studio sizes (reformer Pilates can physically fit only 12). **Rejected.**

### Use Postgres exclusion constraint for capacity (one row per attendee, exclusion on the room)

GiST exclusion gives integer-overlap semantics for non-conflict, not arithmetic-cap semantics. Forcing it shapes ugly. The atomic UPDATE with WHERE clause is simpler and correct. **Rejected.**

### Skill levels as free-text per user

Imposes "beginner / a bit further / pretty good / advanced kinda" diversity in admin. No comparable analytics, no enforcement. **Rejected.**

### No skill-level enforcement; trust users entirely

Acceptable for general fitness; dangerous for tier-3 (combat, oly weightlifting, equestrian). The verification path for tier-3 is not optional. **Rejected** for tier-3; tier-1/2 sports default to `'open'` skill level.

### Implement waitlist with WebSocket-only realtime (no email/push)

Web-only audience subset. Many users book mobile-first via messenger; they need push. Waitlist promotion is a perfect use case for messenger ingress ([ADR-0057](0057-multi-messenger-ingress.md)). **Rejected.**

### Make waitlist promotion auto-confirm

Removes the 30-min response TTL. Risk: user is busy, gets auto-charged for a class they no longer want, has to chargeback. Industry default is opt-in confirmation. **Rejected** in favour of confirmation.
