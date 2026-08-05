# 0106. Membership freeze / pause feature — split between booking and payments services

- **Status:** Proposed
- **Date:** 2026-05-14
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-14 — Proposed (cross-service product feature with explicit ownership decomposition; addresses the universally-expected fitness-platform feature of pausing a membership without cancelling).

## Context

In all major fitness/wellness booking platforms — Cult.fit (IN), Mindbody (US), Glofox (EU), ClassPass — users expect to be able to **freeze or pause** their membership without cancelling outright. Use cases:

- **Travel** ("I'll be away for 3 weeks; don't charge me, save my membership status")
- **Injury / illness** ("Need to skip a month; come back without losing my pricing tier")
- **Seasonal off** ("I don't go to the gym in summer; freeze for July-August")
- **Financial pause** ("Need a break from charges this month; resume next month")

The feature has both **billing and access** components:

- **Billing**: stop charging the user during the paused interval; resume on schedule
- **Access**: prevent new bookings during paused interval (some operators want this; others let user use accumulated credits during pause); preserve membership tier / loyalty status / referral code validity

These two concerns sit naturally in different services per the existing decomposition:

- `sportlegion_payments` owns subscription lifecycle, recurring billing, charge state machine
- `sportlegion_booking` owns access control, membership tier definitions, booking eligibility rules

A single-service implementation forces ownership boundaries to bend awkwardly. The right answer is **split with explicit coordination**.

## Decision

**Membership freeze/pause is implemented as a coordinated cross-service feature: `sportlegion_payments` owns the billing-side pause (no charge during pause), `sportlegion_booking` owns the access-side freeze (booking eligibility rules during pause), with state synchronised via events.**

### State model

A unified user-facing concept "Membership Pause" decomposes into two service-side states:

#### `sportlegion_payments`: Subscription Pause

- States: `active` → `pause_scheduled` → `paused` → `resume_scheduled` → `active`
- Pause start/end dates user-declared at request time
- Billing automation skips charges while in `paused` state
- Pause windows tracked in `subscription_pause_window` table per `subscription_id`
- Constraints (configurable per tenant): max pause duration (default 60 days continuous), max pauses per year (default 2), minimum membership age before pause-eligible (default 30 days)

#### `sportlegion_booking`: Access Freeze

- States: `active` → `frozen_with_credit_use_allowed` | `fully_frozen` → `active`
- Tenant-configurable: during freeze, can user use existing credits? Default: yes for premium tiers, no for basic tiers
- Booking eligibility check includes freeze state; `POST /bookings` rejects with 403 + descriptive error if frozen
- Membership tier preserved during freeze (no demotion)

### Coordination via events

The two services synchronise via the event bus per [ADR-0078](0078-inter-service-event-taxonomy.md):

#### Initiating a pause

User requests pause via UI (renders in booking-app surface):
1. `sportlegion_booking` validates eligibility (membership age, pause history, tenant rules)
2. On valid request, `sportlegion_booking` emits `membership.pause_requested.v1` with `(user_id, tenant_id, requested_start, requested_end)`
3. `sportlegion_payments` consumes the event → schedules subscription pause window → emits `subscription.pause_scheduled.v1` confirming
4. `sportlegion_booking` consumes confirmation → updates user's membership state to `pause_scheduled`
5. User notified per [ADR-0096](0096-push-notification-fallback.md)

#### During pause

- `sportlegion_payments` skips billing on each scheduled charge attempt during pause window
- `sportlegion_booking` enforces booking restrictions per tenant rules
- User-visible: badge in profile "Membership paused until DATE", with "Resume Now" button

#### Resuming pause (auto on end-date)

1. `sportlegion_payments` end-date reached → resumes billing → emits `subscription.resumed.v1`
2. `sportlegion_booking` consumes → restores access state → emits `membership.unfrozen.v1`
3. User notified

#### Resuming early (user-initiated)

User clicks "Resume Now":
1. `sportlegion_booking` emits `membership.early_resume_requested.v1`
2. `sportlegion_payments` consumes → next billing cycle aligned to today → emits `subscription.resumed.v1`
3. `sportlegion_booking` access restored

### Edge cases

- **Pause crosses billing cycle boundary**: pro-rate the previous and next charges; documented in `docs/runbooks/pause-billing-proration.md`
- **Pause across pricing change**: user's grandfathered pricing remains valid through pause; new pricing applies after pause-end if user opts in (or stays grandfathered if eligible)
- **Annual subscriptions with pause**: pause shifts the renewal date forward by pause duration (annual member who pauses 30 days has renewal date push out 30 days)
- **Cancellation during pause**: allowed; subscription closes from pause end; refund per cancellation policy
- **Tenant terminates user during pause**: `sportlegion_booking` overrides; emits `membership.terminated.v1`; payments closes subscription per cancellation flow
- **Pause request crosses tenant cancellation of platform subscription**: tenant-level cancellation cascades; user pauses lost; user can re-enrol on a future tenant if any

### Audit trail

Every pause / resume / early-resume event is recorded in `sportlegion_booking_db.membership_history` with `(user_id, tenant_id, event_type, occurred_at, requested_by_actor_id, actor_role)`. Audit useful for:

- Customer support ("when did I pause?")
- Operator metrics (pause rate, average pause duration, churn-vs-pause-vs-cancel ratios)
- Compliance (DPDP right-to-access — pause history is part of user's data export)

### Tenant configuration

Operators can configure per-tenant pause rules via admin panel:

- `pause_max_duration_days` (default 60)
- `pause_max_per_year` (default 2)
- `pause_minimum_membership_days` (default 30)
- `pause_allow_credit_use` (per-tier mapping; default: premium yes, basic no)
- `pause_allow_self_service` (default true; if false, pause requires operator approval)

### Universal feature (not IN-specific)

Although it surfaced during the India-region planning (Cult.fit makes it culturally expected), the feature is **global** — added uniformly across all regions because all reference UX patterns (Mindbody, Glofox, Cult.fit per [ADR-0107](0107-marketing-service-bounded-context.md)) include it.

### What's *not* in scope

- **Hibernation** (longer-term shutdown without cancellation, e.g. 6+ months) — covered by cancellation + re-enrolment with grandfathered pricing flag
- **Group pause** (operator pauses all memberships at once, e.g. for facility renovation) — separate feature; uses bulk-pause admin endpoint
- **Pause for partial features** (e.g. pause AI assistant but not booking) — out of scope; pause is membership-level

## Consequences

**Easier:**

- **User-expected feature ships uniformly across regions** — no IN/EU/US divergence in feature availability
- **Bounded contexts respected** — payments owns billing; booking owns access; coordination is via events, not cross-service writes
- **Audit trail unified** — all membership-state changes flow through booking's `membership_history`
- **Operator flexibility** — per-tenant configuration accommodates different operator philosophies on pause

**Harder:**

- **Coordination complexity** — two services must remain in sync; event delivery failures need reconciliation logic
- **Edge cases multiply** — pause + cancel + grandfather + tenant-termination all interact; documented carefully
- **Audit log pollution** — pause events add to membership history significantly more than cancel-only patterns
- **Reconciliation overhead** — pause-state-mismatch (booking thinks paused, payments thinks active) requires periodic reconciliation Airflow DAG

## Alternatives considered

### Single-service ownership (booking owns billing pause too)

Decision rejected — booking would have to coordinate billing-engine state, violating the bounded-context separation between operational and money concerns.

### Single-service ownership (payments owns access freeze too)

Decision rejected — payments would have to know about booking-time eligibility rules, again violating bounded-context.

### Pause as cancellation + re-enrolment

Decision rejected — cancellation breaks grandfathered pricing, loses loyalty status, and creates churn-recorded events that misrepresent the user behaviour. Pause is a distinct concept, not a cancel-redo.

### Tenant-side opt-out (some tenants don't get pause)

Decision rejected — feature is universally expected; tenant operators who don't want it can configure `pause_max_per_year=0` to effectively disable.

## See also

- [ADR-0009](0009-pricing-model.md) — pricing model that pause interacts with
- [ADR-0015](0015-payment-provider-abstraction.md) — payment provider must support pause/resume API
- [ADR-0068](0068-subscription-billing.md) — subscription lifecycle this extends
- [ADR-0073](0073-multi-tenancy-organization.md) — per-tenant configuration model
- [ADR-0078](0078-inter-service-event-taxonomy.md) — events for cross-service coordination
- [ADR-0085](0085-airflow-data-pipeline-orchestration.md) — reconciliation DAG hosting
- [ADR-0093](0093-india-payment-providers.md) — Razorpay/Cashfree pause/resume API support
- [ADR-0096](0096-push-notification-fallback.md) — user notifications for pause events
- [ADR-0107](0107-marketing-service-bounded-context.md) — Cult.fit/Mindbody/Glofox reference UX (pause is universal)
