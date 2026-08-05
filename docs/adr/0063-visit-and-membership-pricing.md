# 0063. Visit modes and membership pricing: drop-in, monthly, yearly

- **Status:** Proposed
- **Date:** 2026-04-25
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-25 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0015](0015-payment-provider-abstraction.md) gives us per-booking payment as a primitive. That alone is not enough for the sport domain — every modern gym offers some mix of *drop-in*, *class packs*, *monthly memberships*, and *yearly memberships*. Not modelling this properly forces customers and admins into a per-booking-payment fiction that mismatches industry norms and breaks the Stripe Subscriptions integration ([ADR-0068](0068-subscription-billing.md)) we'll need.

We need to fix the **visit mode** vocabulary and the **membership product** model at launch — narrow enough to ship, broad enough to cover the actual industry and avoid the third-quarter rewrite. Per user direction, we explicitly skip "class packs" (10-pack, 20-pack), "free-pass", and "time-windowed access (off-peak only)" at launch. They're well-known industry products; we judge their incremental modelling cost as not worth the launch-tier complexity. They can be added as new visit modes later without breaking the model.

[ADR-0009](0009-pricing-model.md) gives us the per-`(Service, Location)` pricing primitive. This ADR layers visit-mode shapes on top. [ADR-0068](0068-subscription-billing.md) handles the Stripe Subscriptions wiring.

## Decision

### Visit modes at launch (closed enum)

```python
class VisitMode(StrEnum):
    DROP_IN          = "drop_in"          # one-off paid attendance
    MEMBERSHIP_MONTH = "membership_month" # monthly recurring billed via Stripe Subscriptions
    MEMBERSHIP_YEAR  = "membership_year"  # yearly recurring billed via Stripe Subscriptions
```

Three values. No class-pack, no free-pass, no off-peak-only at launch. Adding any of these later is a controlled extension — new enum value, new pricing rules, new admin flow.

### `MembershipPlan` table

A membership is a *catalogued product*, not a free-form charge. Each plan is a row with explicit access rules:

```sql
CREATE TABLE membership_plan (
    id                       UUID PRIMARY KEY,                -- UUIDv7
    code                     TEXT NOT NULL UNIQUE,            -- 'standard_month', 'unlimited_year', 'crossfit_month'
    name_i18n                JSONB NOT NULL,
    description_i18n         JSONB NOT NULL,
    visit_mode               TEXT NOT NULL,                   -- 'membership_month' | 'membership_year'
    location_scope           TEXT NOT NULL,                   -- 'single_location' | 'all_locations'
    location_id              UUID REFERENCES location (id),   -- required iff location_scope = 'single_location'
    price_amount             NUMERIC(12,2) NOT NULL,
    currency                 CHAR(3) NOT NULL,                -- ISO 4217
    billing_period           TEXT NOT NULL,                   -- 'month' | 'year'
    auto_renew_default       BOOLEAN NOT NULL DEFAULT true,
    minimum_term_months      SMALLINT,                        -- e.g. 3 = "3-month minimum commitment"
    cancellation_notice_days SMALLINT NOT NULL DEFAULT 0,     -- 0 = anytime; 30 = 30-day notice
    visit_allowance          TEXT NOT NULL,                   -- 'unlimited' | 'capped'
    visits_per_period        INT,                             -- iff allowance = 'capped'
    included_session_formats TEXT[] NOT NULL,                 -- subset of SessionFormat enum (ADR-0062)
    included_sport_families  TEXT[],                          -- NULL = all; subset of sport.family
    excluded_service_codes   TEXT[],                          -- explicit blocklist
    active                   BOOLEAN NOT NULL DEFAULT true,
    stripe_price_id          TEXT,                            -- ADR-0068
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (code, location_id)
);
CREATE INDEX ON membership_plan (location_id) WHERE active = true;
CREATE INDEX ON membership_plan (visit_mode);
```

Key product axes:

- **`location_scope`** — single-gym membership ("Berlin Mitte Plan") vs network-wide ("SportLegion All-Access"). Network-wide is a major upsell and pricing tier.
- **`included_session_formats`** — group-only memberships are common ("classes-only plan"), personal-training memberships separate ("PT Pack 4/month"). Format subset enforced at booking time.
- **`included_sport_families`** — "Yoga & Pilates Membership" filters to `mind_body` family. NULL means all sports.
- **`visit_allowance`** — `unlimited` is the default high-tier; `capped` (with `visits_per_period`) covers entry-level plans like "8 visits/month for €49".

### `Membership` table — a user's actual subscription

```sql
CREATE TABLE membership (
    id                  UUID PRIMARY KEY,                -- UUIDv7
    user_id             UUID NOT NULL REFERENCES users (id),
    plan_id             UUID NOT NULL REFERENCES membership_plan (id),
    status              TEXT NOT NULL,                   -- 'active' | 'cancelled' | 'past_due' | 'paused' | 'expired'
    started_at          TIMESTAMPTZ NOT NULL,
    current_period_start TIMESTAMPTZ NOT NULL,
    current_period_end   TIMESTAMPTZ NOT NULL,
    cancel_requested_at  TIMESTAMPTZ,
    cancel_effective_at  TIMESTAMPTZ,                    -- end of current period if notice required
    paused_at            TIMESTAMPTZ,
    paused_until         TIMESTAMPTZ,                    -- 'medical pause' / 'travel pause' bounded by policy
    visits_used_this_period INT NOT NULL DEFAULT 0,
    stripe_subscription_id TEXT,                        -- ADR-0068
    auto_renew          BOOLEAN NOT NULL DEFAULT true,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON membership (user_id, status);
CREATE INDEX ON membership (current_period_end) WHERE status = 'active';
```

Note the deliberate overlap with the existing `Membership` table from DESIGN.md, which represents *role* assignments (CLIENT / TRAINER / ADMIN). We rename that table:

```sql
ALTER TABLE membership RENAME TO role_membership;
```

…before introducing this `membership` table for subscription products. Rename is part of the same migration; foreign keys in old `membership` tighten to `role_membership`. Two distinct domains, two distinct tables.

### Booking → Membership reconciliation

A booking can be paid in three ways, captured by:

```sql
ALTER TABLE booking
    ADD COLUMN visit_mode TEXT NOT NULL,                    -- 'drop_in' | 'membership_month' | 'membership_year'
    ADD COLUMN membership_id UUID REFERENCES membership (id),
    ADD COLUMN payment_id UUID REFERENCES payment (id);     -- existing
```

- `visit_mode = 'drop_in'` → `payment_id` is the per-booking payment ([ADR-0015](0015-payment-provider-abstraction.md)).
- `visit_mode = 'membership_*'` → `membership_id` is the consuming membership; no `payment_id` (the subscription paid the bill periodically).

Booking creation logic:

1. User picks a Service. UI shows Drop-in price + applicable membership plans the user owns.
2. If the user has an active membership covering this Service (format + sport_family + location all match the plan's allowances), default to `membership_*` visit mode.
3. If the membership has `visit_allowance = capped` and `visits_used_this_period >= visits_per_period`, fall through to drop-in.
4. If no membership covers, drop-in is the only option. Stripe charge fires per [ADR-0015](0015-payment-provider-abstraction.md).
5. On booking confirmation: if `visit_mode = membership_*`, atomically increment `visits_used_this_period` (via `UPDATE ... SET visits_used_this_period = visits_used_this_period + 1 WHERE id = ? AND visits_used_this_period < visits_per_period RETURNING *` — fail the booking if zero rows updated, which is the race-safe "ran out of visits" path).

### Cancellation logic

A `Booking` cancelled with a `membership_*` `visit_mode` decrements `visits_used_this_period` if cancellation occurs before a configurable window (default: 12 hours pre-class). After that window, the visit "burns" — industry standard, prevents flake-and-rebook gaming.

Window is per-`MembershipPlan` (`visits_used_decrement_window_hours INT NOT NULL DEFAULT 12`) so premium plans can offer "cancel anytime" while entry-level plans keep the burn rule.

### Membership pause

Mid-tier industry feature. A user freezes their membership for medical, travel, or financial reasons — period boundaries shift forward by the pause duration; no billing during pause; visit allowance preserved.

- `paused_at` / `paused_until` set when admin (or self-service) initiates a pause.
- Stripe Subscription is paused via the Subscriptions API (manage_payment_status) per [ADR-0068](0068-subscription-billing.md).
- Pauses are *bounded by plan policy* (`max_pause_days_per_year` on `MembershipPlan`) — a user can't pause indefinitely. Default cap: 30 days/year.
- Bookings during pause are blocked at booking time with a "membership paused" error; user falls through to drop-in (with explicit confirmation, since they likely forgot).

### Cancellation policies and notice

`MembershipPlan.cancellation_notice_days` carries the policy:

- `0` (anytime) — premium-default; user clicks cancel, cancel_effective_at = now (or end of current period, see below).
- `30` (30-day notice) — common entry-level; cancel_requested_at = now, cancel_effective_at = now + 30 days. User retains access during notice.
- `0` with end-of-period billing — Stripe's default behaviour: cancel-immediate stops auto_renew but access continues until `current_period_end`.

`MembershipPlan.minimum_term_months` blocks cancellation before the term expires unless admin override (refund/exception).

### Network-wide vs single-location

`location_scope = 'all_locations'` plans require coordination at booking time — the user can book any class at any location their membership covers. Implementation: when filtering bookings by user, the membership's location list (one or all) is part of the access check.

### Pricing relationship to drop-in

`MembershipPlan.price_amount` is independent of `Service.price` (drop-in price). A plan priced at €99/month can give unlimited group classes that cost €15 drop-in each. The plan's economic logic is the operator's call; the system enforces what the plan says, not what's "fair."

### Migration shape

The migration that introduces this is expand-contract per [ADR-0007](0007-migration-safety-policy.md):

1. Expand: add `visit_mode`, `membership_id` columns to `booking` (nullable initially); create `membership_plan`, `membership` tables; rename old `membership` to `role_membership`.
2. Backfill: any existing bookings get `visit_mode = 'drop_in'`.
3. Contract: `ALTER COLUMN visit_mode SET NOT NULL`.

### Observability

- `membership_active_total{plan_code, location_id, billing_period}` — gauge; the operational North Star ("how many active subs per plan").
- `membership_status_transition_total{from_status, to_status}` — counter; flags churn.
- `membership_visits_used_distribution` — histogram of `visits_used_this_period / visits_per_period` for capped plans; reveals whether plans are appropriately priced (consistently >100% used = under-priced; consistently <30% = over-priced for the segment).
- `membership_pause_active_total` — gauge.
- `booking_visit_mode_total{visit_mode}` — counter; revenue mix signal.

## Consequences

**Easier:**
- Three visit modes cover ~95% of gym revenue without class-pack complexity at launch.
- Membership semantics (pause, cancel, capped allowance, location scope) match Stripe Subscriptions cleanly ([ADR-0068](0068-subscription-billing.md)).
- Booking-time logic has clear precedence: membership > drop-in.
- AI Skills can answer "do I have any visits left this month?" — straightforward query against `membership.visits_used_this_period`.

**Harder:**
- Renaming the existing `Membership` (role) table is a real migration — handled via expand-contract ([ADR-0007](0007-migration-safety-policy.md)).
- Race-safe visit-counter increment requires the WHERE-clause atomic update pattern. Easy to get wrong.
- Class-pack deferral creates a real product gap; some operators will want it from day one. We accept that and document it as Phase B work.

## Alternatives considered

### Add class packs (10-pack / 20-pack) at launch

User explicit guidance: defer. Adds another visit mode (`class_pack`) with consumption tracking, expiry dates, refund-on-unused logic. Doable but doubles the launch surface. **Rejected for launch.**

### Off-peak-only memberships at launch

User explicit guidance: defer. Requires time-of-day rules in the visit-mode evaluation, which is not zero work. Industry-common at large gym chains; not differentiating for our launch. **Rejected for launch.**

### Single membership table without `MembershipPlan` (free-form)

Each user types their own subscription terms. Uncatalogued, unanalysable, impossible to integrate with Stripe Products. **Rejected with prejudice.**

### Tie membership to a single `Service` (one membership per service type)

Operationally annoying — most gym memberships span many services. Imposes a 1:N upgrade later. **Rejected.**

### Use Stripe Customer Portal for all membership management

Tempting — Stripe ships an excellent self-service portal. We'd lose the policy enforcement that lives in our domain (pause limits, minimum-term blocks, location-scope checks). Stripe Subscriptions is the *billing* primitive; the *product policy* layer is ours. **Rejected** as the sole solution; we use Stripe Customer Portal for payment-method updates only ([ADR-0068](0068-subscription-billing.md)).

### Per-booking-only (no memberships at all)

Doesn't match sport-industry economics. A gym pricing only by visit will lose to a competitor with a €49 monthly. **Rejected.**
