# 0062. Session formats: group, personal, mini-group — with 1-hour default duration

- **Status:** Proposed
- **Date:** 2026-04-25
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-25 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

A `Service` in the sport domain is not 1:1 by default. A yoga class has 25 students; a personal training session has 1; a "small group" CrossFit class is 4-6; a tennis camp is a half-day with 8 kids. Pricing, capacity, scheduling, and AI dispatch all branch on which format the service is.

We need a **fixed, small, closed enum** of formats so:
- Booking-time logic (capacity check, waitlist, drop-in pricing) can branch consistently.
- AI Skills ([ADR-0052](0052-ai-skills-above-tools.md)) can route "find me an availability" against the correct format.
- Pricing ([ADR-0009](0009-pricing-model.md), [ADR-0063](0063-visit-and-membership-pricing.md)) has a clear axis to layer on top.
- Analytics groups across format meaningfully.

Adding formats later is fine; making the enum open at launch is not — every new ad-hoc format adds branching everywhere downstream.

## Decision

### Format enum at launch

```python
class SessionFormat(StrEnum):
    GROUP        = "group"        # 7+ participants; capacity defined per-class
    MINI_GROUP   = "mini_group"   # 3-6 participants; capacity defined per-class
    PERSONAL     = "personal"     # 1:1, trainer + one client
    PAIR         = "pair"         # 2 clients with one trainer (e.g. couples training, parent+child)
    SELF_LED     = "self_led"     # client + facility resource (court / lane / machine), no trainer
```

Five values, closed. Adding a sixth requires an ADR amendment.

The `Service` table gets `format_code SessionFormat NOT NULL` ([ADR-0061](0061-sport-catalog.md) introduces the column).

#### Why these five and not others

- **`group` vs `mini_group`** is the single split clients consistently care about and pay differently for. "Small group personal training" is a real product category at most modern gyms — the price sits between group and personal, and the cap is ≤ 6 by industry convention.
- **`pair`** is the "2-person personal" — common for couples, parent+child, training partners. Folding it into `personal` would be wrong for pricing (pair sessions often discount per-person below 2× personal); folding it into `mini_group` would be wrong for AI routing (pair is *named*, mini-group is *open enrolment*).
- **`self_led`** is the access-without-trainer mode (drop-in to use a court, lane, machine, room) — present at almost every gym, structurally distinct because there's no trainer constraint, only resource availability. [ADR-0067](0067-equipment-and-resource-booking.md) covers the resource side.

#### What's NOT a format (left out deliberately)

- **`workshop` / `seminar`** — these are time-bounded events, not recurring scheduled formats. Modelled as a Booking with a longer duration and the `group` format; tagged via Service metadata, not a new format.
- **`kids_class` / `seniors_class`** — these are *audience* (the `gender_target` / `age_target` Service columns), not a format. `Group` format with `age_target=kids`.
- **`drop_in` / `subscription`** — these are *visit modes* ([ADR-0063](0063-visit-and-membership-pricing.md)), not formats. A group class can be paid drop-in or by subscription.
- **`virtual` / `online_class`** — out of scope for the booking-physical-locations launch. If added, it's a dedicated ADR with its own resource (Zoom URL, replay artefact, etc.).

### Default duration: **60 minutes**

Every `Service` carries `duration_minutes` ([ADR-0009](0009-pricing-model.md)). At launch:

- **Default**: 60 minutes for any new Service unless explicitly overridden.
- **Common alternative durations** the UI surfaces as quick-picks: 30, 45, 60, 75, 90, 120 minutes.
- **Pre-set per family** (admin-overridable):
  - Group fitness / yoga / Pilates / dance: 60 min.
  - Personal training: 60 min default; 30/45 min are common short variants.
  - Tennis lesson: 60 min default; tennis groups often 75/90 min.
  - Combat sports class: 60-90 min default.
  - Swimming lessons: 30/45 min for kids, 60 min for adults.
  - CrossFit / HIIT class: 60 min (industry standard "WOD plus warmup plus cooldown").
  - Boxing / MMA / BJJ training: 90 min.

Why 60 is the default and not 45 or 50:
- Industry convention in mass-market urban fitness. ClassPass, Mindbody, Glofox all default to 60-min schedules; clients expect it.
- Round-hour scheduling makes calendar UI cleaner. 13:00, 14:00, 15:00 stack visibly.
- Most fitness science around session-length finds 45-75 min optimal; 60 sits in the middle.
- It's a *default*, not a constraint — a swim class can still be 30 minutes and a tennis lesson 90.

`Booking.start_at` and `end_at` ([ADR-0003](0003-timestamp-range-slot-model.md)) are the source of truth for actual duration; `Service.duration_minutes` is the catalogue's expected duration used to pre-fill `end_at` when the booking is created.

### Capacity: format-driven defaults, per-Service overrides

A `Service` row gets:

```sql
ALTER TABLE service
    ADD COLUMN capacity_min INT NOT NULL DEFAULT 1,
    ADD COLUMN capacity_max INT NOT NULL,
    ADD COLUMN capacity_default INT NOT NULL;          -- typical seat count for booking ops
```

Per-format defaults (admin-overridable):

| Format | `capacity_min` | `capacity_default` | `capacity_max` |
| --- | --- | --- | --- |
| `personal` | 1 | 1 | 1 |
| `pair` | 2 | 2 | 2 |
| `mini_group` | 3 | 4 | 6 |
| `group` | 4 | 12 | 50 |
| `self_led` | 1 | 1 | (resource capacity, [ADR-0067](0067-equipment-and-resource-booking.md)) |

`personal` / `pair` have rigid capacity (the format defines it). `mini_group` and `group` are flexible — yoga at a 50-mat studio caps at 50; Pilates reformer studio caps at 12 (number of reformers). [ADR-0066](0066-class-capacity-waitlist-skill-levels.md) covers waitlist behaviour when capacity is reached.

### Pricing implications (deferred to ADR-0063)

Each format has a different default pricing shape (per-person versus per-class versus per-resource-hour). [ADR-0063](0063-visit-and-membership-pricing.md) carries that detail. This ADR fixes the format vocabulary; pricing is the layer on top.

### AI Skills implications

The `intent_router` ([ADR-0016](0016-rag-as-langgraph-stategraph.md), [ADR-0052](0052-ai-skills-above-tools.md)) gains awareness of format:

- "Book me a personal training session at 18:00" → `find_next_available_slot(format=personal, ...)`.
- "What yoga classes run tomorrow morning?" → `lookup_availability(format=group, sport_family=mind_body, time_window=...)`.
- "I want to use the squash court for an hour Saturday afternoon" → `find_resource_availability(resource_type=court, sport=squash, ...)` (self_led path, [ADR-0067](0067-equipment-and-resource-booking.md)).

Skills inspect `Service.format_code` to filter; the format is part of the intent classification.

### Observability

- `service_by_format_total{format_code, location_id}` — gauge.
- `booking_by_format_total{format_code, status}` — counter.
- `format_capacity_utilisation_ratio{format_code}` — histogram of `current_attendance / capacity_max` per booking (group classes that consistently fill above 80% are promotion candidates; consistent <30% are demotion candidates).

## Consequences

**Easier:**
- One clean axis (format) for capacity logic, pricing, AI dispatch, analytics.
- Group / mini_group / personal / pair / self_led covers ~99% of gym-business catalog.
- `self_led` handles "I just want to use the court" without a special-case workflow.

**Harder:**
- Adding a sixth format (e.g. `bootcamp` for outdoor mass classes) needs an ADR amendment — by design.
- `pair` has odd pricing semantics (per-pair, not per-person); admin needs to be careful when entering price. Admin UI surfaces this with a "this price applies to the whole pair" hint.
- `self_led` overlaps with [ADR-0067](0067-equipment-and-resource-booking.md) resource booking — two concepts for the same operational moment. Documented in 0067 as the integration boundary.

## Alternatives considered

### One format only ("session"), let admin set capacity per-Service

Simplest schema. Loses every downstream dispatch and pricing differentiation. Becomes a free-text-flavour design where capacity is the only signal. **Rejected.**

### Many formats: workshop, retreat, camp, masterclass, intensive, …

Open-ended creep. Each new format multiplies branching in pricing, AI routing, capacity rules. A workshop is a `group` format with longer duration and possibly different `Service` metadata; an intensive is the same. The format axis stays bounded; modulation belongs on `Service` columns. **Rejected.**

### Skip `pair`; treat as `mini_group with capacity_max=2`

Sounds elegant; loses naming clarity in admin and in customer-facing language. "Couples Personal Training" is a SKU customers actively shop for; flattening it to "mini-group of 2" is a UX loss. Pricing is also distinct (often per-pair, not 2× per-person). **Rejected.**

### Make duration mandatory per-Service with no default

Defaults reduce data-entry friction enormously when a chain operator imports 200 services. The 60-min default is overrideable for every Service — it's a UX optimisation, not a constraint. **Rejected** in favour of the default.

### 50-minute default to match clinical / academic hour conventions

Genuinely common in physiotherapy and academic teaching. Out of step with mass-market gym scheduling. **Rejected** for the launch default; left as a per-Service override for therapy-flavoured offerings.
