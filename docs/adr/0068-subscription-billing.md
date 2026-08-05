# 0068. Subscription billing: Stripe Subscriptions extension to the payment provider abstraction

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0015](0015-payment-provider-abstraction.md) establishes the per-location pluggable `PaymentProvider` Protocol with one-shot `create_payment` / `capture_payment` / `cancel_payment` / `verify_webhook` methods. That covers per-booking drop-in payments cleanly.

Memberships ([ADR-0063](0063-visit-and-membership-pricing.md)) introduce a fundamentally different billing shape:

- **Recurring**, not one-shot — monthly or yearly cycles, indefinitely until cancelled.
- **State machines** — active / past_due / paused / cancelled / expired, with provider-side semantics.
- **Mid-cycle changes** — proration on plan upgrades, plan downgrades at period boundaries, price changes on renewal.
- **Failed-payment retry logic** — Stripe Smart Retries, dunning emails, grace periods.
- **Customer Portal** — Stripe ships UI for payment-method updates, plan changes, cancellation. Using their portal vs. building our own is a call worth making explicitly.

The current `PaymentProvider` abstraction doesn't fit this shape. We need an extension that handles subscriptions as first-class citizens, integrates with [ADR-0063](0063-visit-and-membership-pricing.md) `MembershipPlan` / `Membership`, and respects [ADR-0015](0015-payment-provider-abstraction.md)'s per-location provider selection.

## Decision

### Stripe Subscriptions as the launch implementation

Stripe Subscriptions is the most mature recurring-billing system available; it ships with proration, dunning, customer portal, tax handling, payment-method management, and a mature webhook contract. Building any of these from scratch is a multi-month detour.

For per-location provider selection ([ADR-0015](0015-payment-provider-abstraction.md)):

| Region | Subscription provider |
| --- | --- |
| EU (Paris) | Stripe Subscriptions — **cards default**, SEPA Direct Debit (*prélèvement automatique*) offered alongside; both equally first-class |
| EU (Berlin) | Stripe Subscriptions — **SEPA Direct Debit (*Lastschrift*) default**, cards offered alongside; SEPA preference reflects German consumer norms |
| EU (Rome) | Stripe Subscriptions — **cards default**, SEPA Direct Debit (formerly *RID*, now SDD) offered alongside; both equally first-class |
| US (LA) | Stripe Subscriptions |
| IN (Mumbai) | Razorpay Subscriptions (UPI AutoPay first-class) — mapped to Stripe-Subscriptions-like Protocol; Cashfree as backup |

At launch: Stripe Subscriptions in EU/US first (with **SEPA Direct Debit enabled across all three EU locations** per [SEPA section below](#sepa-direct-debit-for-eu-paris--berlin--rome), with per-location default-payment-method picked to match local consumer culture); Razorpay and Cashfree subscription adapters are **stub implementations** following the same pattern as one-shot payment providers in [ADR-0015](0015-payment-provider-abstraction.md). Real Razorpay / Cashfree subscription wiring lands in a later phase.

### `SubscriptionProvider` Protocol

Extends the [ADR-0015](0015-payment-provider-abstraction.md) per-location provider abstraction:

```python
class SubscriptionProvider(Protocol):
    location_id: UUID

    async def create_customer(self, user_id: UUID, email: str, locale: str) -> ProviderCustomerRef:
        """Idempotent: returns existing customer for a known user_id+location."""

    async def attach_payment_method(self, customer: ProviderCustomerRef, payment_method_token: str) -> None:
        """Token comes from client-side SDK (Stripe Elements / Razorpay SDK / Cashfree Drop)."""

    async def create_subscription(
        self,
        customer: ProviderCustomerRef,
        plan: MembershipPlan,
        idempotency_key: str,
    ) -> ProviderSubscriptionRef:
        """Creates the recurring subscription; returns provider-side reference."""

    async def cancel_subscription(
        self,
        subscription: ProviderSubscriptionRef,
        cancel_at_period_end: bool,
    ) -> None:
        """If cancel_at_period_end=True, access continues until period_end; otherwise immediate."""

    async def pause_subscription(
        self,
        subscription: ProviderSubscriptionRef,
        resumes_at: datetime,
    ) -> None:
        """Halt billing; user retains the row but no charges accrue. Provider semantics vary."""

    async def resume_subscription(self, subscription: ProviderSubscriptionRef) -> None:
        """Restart billing; new period begins."""

    async def update_payment_method(
        self,
        subscription: ProviderSubscriptionRef,
        payment_method_token: str,
    ) -> None:
        """User updates card on file."""

    async def open_customer_portal_session(
        self,
        customer: ProviderCustomerRef,
        return_url: str,
    ) -> str:
        """Returns hosted-portal URL; user redirected there for self-service."""

    async def verify_webhook(self, headers: dict, body: bytes) -> WebhookEvent | None:
        """Provider-specific signature verification; returns parsed event or None on failure."""

    async def reconcile_subscription(self, subscription: ProviderSubscriptionRef) -> SubscriptionState:
        """Pull authoritative state from provider; used for periodic reconciliation."""
```

`MembershipPlan` ([ADR-0063](0063-visit-and-membership-pricing.md)) has `stripe_price_id TEXT` already. Provider-specific identifiers added per provider:

```sql
ALTER TABLE membership_plan
    ADD COLUMN razorpay_plan_id TEXT,
    ADD COLUMN cashfree_plan_id TEXT;
```

Only one of `stripe_price_id` / `razorpay_plan_id` / `cashfree_plan_id` is non-null per plan, matching the location's chosen provider. For any EU Stripe plan (Paris / Berlin / Rome) using SEPA Direct Debit, the `stripe_price_id` is reused — SEPA is a payment method on the Stripe customer, not a separate plan.

### Subscription lifecycle

```
draft → active ─┬─ paused ─→ active
                ├─ past_due ─→ active (retry success) | cancelled (retry exhausted)
                ├─ cancelling (cancel_at_period_end=true) ─→ cancelled
                └─ cancelled (immediate) → expired (after grace)
```

State transitions are driven by webhook events from the provider:

- `customer.subscription.created` — sync to `Membership.status = 'active'`.
- `invoice.paid` — extends `current_period_end`; resets `visits_used_this_period = 0`.
- `invoice.payment_failed` — `Membership.status = 'past_due'`; Stripe Smart Retries kick in (configurable: 3 attempts over 21 days). User retains class access during this window per Stripe's `default_grace_period` setting.
- `customer.subscription.paused` — `Membership.status = 'paused'`.
- `customer.subscription.resumed` — `Membership.status = 'active'`.
- `customer.subscription.deleted` — `Membership.status = 'cancelled'` (or `'expired'` if final).

Webhook handler is idempotent — same event-id processed twice should be a no-op.

### Stripe Customer Portal vs custom UI

[ADR-0063](0063-visit-and-membership-pricing.md) explicitly **rejects** Stripe Customer Portal as the *sole* solution because membership policy (pause limits, minimum-term blocks, location-scope checks) lives in our domain.

**Decision**: hybrid approach.

- **Custom UI** (in our admin / customer settings) for: pause requests (validated against plan policy), plan upgrades/downgrades (validated against plan visibility, location scope), cancellation (validated against minimum-term).
- **Stripe Customer Portal** opened via deep-link for: payment-method updates, viewing invoice history.

Implementation: our app initiates a Customer Portal session with restricted features (only allow `payment_method_update` and `invoice_history`) via Stripe's portal-config API.

### SEPA Direct Debit for EU (Paris / Berlin / Rome)

SEPA Direct Debit is a pan-European payment scheme covering 41 countries and territories as of 2026 (30 EEA members + UK + CH + microstates + Albania, Montenegro, Moldova, North Macedonia, Serbia), governed by EU Regulation 260/2012 and operated by the European Payments Council. **All three of our EU locations sit inside SEPA by default** — the question is not "is it available", but "what is the per-country cultural default" and "how do we surface it in checkout UI". Stripe supports SEPA Direct Debit natively as a Payment Method for Subscriptions — no separate provider integration needed regardless of which of the three EU countries the location is in.

**Per-country cultural default**:

| Location | Local term | Cultural default | Notes |
|---|---|---|---|
| Berlin (DE) | *Lastschrift* | **SEPA primary**, cards secondary | German consumer-billing culture is SEPA-first by tradition; SaaS like Spotify DE / Netflix DE / mature gym chains default to SEPA. Card-first feels foreign to many German users. |
| Paris (FR) | *prélèvement automatique* | **Cards primary**, SEPA secondary (mature) | French B2C is card-default for online checkout, but SEPA Direct Debit is mature and widespread for recurring (~14.2% of all transactions in H1 2023 per Banque de France). Both should be offered. |
| Rome (IT) | formerly *RID*, now SDD | **Cards primary**, SEPA secondary (mature) | Italian SEPA migrated from the legacy *RID* system; common for utility bills, insurance, gym memberships. Cards still dominate online checkout but SEPA is well-recognised and widely adopted. |

The per-location `default_payment_method_type` field on `Location` (with values `card` / `sepa_debit`) drives checkout UI — users can always toggle to the other method, but the default reflects local norms.

**Common configuration (all three EU locations)**:

- `payment_method_types` includes both `card` and `sepa_debit`; only the default ordering differs per location
- SEPA mandate text presented at signup (legal requirement under EU SEPA Regulation 260/2012) — localised per location (DE/FR/IT/EN), stored as `sepa_mandate_text_version` per [ADR-0021](0021-compliance-posture.md) consent-flag pattern
- Mandate Reference Identifier (UMR) generated per subscription; stored on `membership` row; surfaced on invoices per local invoicing conventions (German *Pflichtangaben*, French *mention obligatoires*, Italian *fattura* requirements)

**Operational specifics (uniform across the SEPA zone)**:

- **Settlement timing**: SEPA Direct Debit settles in **2-5 business days** vs cards' near-instant authorisation. `Membership.status = 'active'` set on Stripe `payment_intent.processing` event (not `succeeded`) for SEPA, with `payment_intent.succeeded` confirming clearance. Failures (insufficient funds, mandate disputes) surface 1-3 days later via `charge.failed` webhook.
- **Mandate cancellation**: SEPA mandates can be cancelled by the user through their bank — Stripe surfaces this as `mandate.updated` with `status = 'inactive'`. Our handler treats this as `subscription.payment_failed`, triggers dunning chain (notify user, prompt for new mandate or fall back to card).
- **Chargeback window**: SEPA Direct Debit allows the payer to dispute a charge for **8 weeks unconditionally**, **13 months if mandate was unauthorised** (uniform EU-wide rule per SEPA Rulebook). This is much wider than card chargebacks. Surface this risk in `subscription_sepa_chargeback_total{location_code}` metric with monthly-cohort tracking per location; flag any tenant whose chargeback rate exceeds 0.5% (Stripe SEPA Direct Debit threshold for risk review).
- **Smart Retries**: limited for SEPA — failed direct debits cannot be silently retried like cards (each retry can cost the customer a bank fee in DE/FR/IT). Default policy: **single retry after 5 business days**, then dunning chain (notify + offer card-fallback).

**Cost advantage (drives the EU-wide enablement decision)**: SEPA Direct Debit fees are typically **0.1-0.3%** of transaction amount versus **1-3%** for cards. At Launch scale this is rounding noise; at Growth scale (Mindbody-class operator with recurring memberships across EU network) it materially changes margin. Enabling SEPA across all three EU locations from launch — not just Berlin — keeps the option open without future migration work.

**UI implication**: each EU checkout flow surfaces both methods, with default picked from `Location.default_payment_method_type`. Localised copy uses local payment-method terminology (*Lastschrift* / *prélèvement automatique* / *addebito SDD*) so users recognise the mechanism in their own language.

**Why not GoCardless or other SEPA-specialist providers**: Stripe's SEPA support is mature enough for our launch scale across all three EU locations; adding GoCardless adds a vendor with overlapping primitives. Re-evaluation trigger: sustained EU-aggregate SEPA chargeback rate > 0.3% or settlement timing problems > 5% failed payments — at that point GoCardless's Direct Debit specialisation may be worth the integration cost. Re-evaluation is per-EU-region, not per-country.

### Mid-cycle plan changes

- **Upgrade** (cheaper → pricier plan): immediate, with proration. Stripe's default proration calculates the unused portion of the current invoice as a credit toward the new plan's first invoice. We display the prorated amount before user confirms.
- **Downgrade** (pricier → cheaper plan): scheduled at `current_period_end`. User retains access at current tier until period end, then transitions. Avoids refund handling.
- **Plan switch within same price tier**: at `current_period_end` (no proration needed).

### Failed-payment handling

Stripe Smart Retries by default attempts charge 3 times over 21 days. During this window:

- Day 0 (failed payment): `Membership.status = 'past_due'`. User notified via email + messenger (per [ADR-0057](0057-multi-messenger-ingress.md)).
- Days 1-7: silent retries; user retains full access.
- Day 7+: messenger reminders to update payment method; access maintained.
- Day 21 (final failure): `Membership.status = 'cancelled'`. Bookings beyond this point fall through to drop-in pricing.

Configurable per-plan (`MembershipPlan.dunning_grace_days INT NOT NULL DEFAULT 21`). High-tier plans may extend the grace period (member-friendly); entry-level plans may shrink it.

### Tax handling

Stripe Tax automatic-collection enabled for EU/US locations:

- VAT collection in EU per location's country of operation.
- Sales tax for US (state-level).
- Both surface to user at checkout transparently.

Razorpay and Cashfree handle their own jurisdiction's taxes (Indian GST per [ADR-0102](0102-gst-oidar-compliance-india.md)) — the provider integration includes tax-line passthrough.

### Currency and pricing

`MembershipPlan` carries `currency` ([ADR-0063](0063-visit-and-membership-pricing.md)). Stripe Price objects are created per (plan, currency) — multi-currency plans are multiple Stripe Prices under one Stripe Product. Currency is fixed per location's primary currency at plan creation.

User signing up gets the plan's price in the location's currency. Cross-border users (Indian visitor booking at Paris) pay the Paris-Stripe-EUR price; they do not get auto-conversion.

### Reconciliation job

Daily reconciliation job:

1. For each active `Membership`, call `provider.reconcile_subscription(stripe_subscription_id)`.
2. Compare provider state against our `Membership.status` and `current_period_end`.
3. If divergent, log to `subscription_reconciliation_drift_total{plan_code, drift_kind}`. Flag for admin review.

This catches webhook-delivery failures (rare but real) and provider-side mutations (admin Stripe Dashboard edit not webhook-fired).

### Audit and observability

- `subscription_lifecycle_event_total{event_type, plan_code}` — counter.
- `subscription_payment_success_ratio{plan_code}` — gauge (rolling 30-day).
- `subscription_dunning_total{outcome}` — counter; outcome ∈ `{recovered, lost}`.
- `subscription_pause_active_total` — gauge.
- `subscription_reconciliation_drift_total` — counter; should be ~0; non-zero is a webhook/operational issue.
- `subscription_revenue_recurring_usd_total{plan_code, location_id, billing_period}` — gauge (sum of active monthly + amortised yearly revenue), the cleanest MRR metric.

Audit log entries (per [ADR-0011](0011-interaction-log-vs-audit-log.md)):

- Subscription creation, cancellation, pause, plan change.
- Payment-method update.
- Failed payment + recovery.

### Compliance and PII

- **Card and bank-account data never touches our infrastructure.** Stripe Elements / Razorpay SDK / Cashfree Drop tokenise on the client side; SEPA Direct Debit IBAN is collected through Stripe's hosted Payment Element, never traversing our backend. We store only Stripe customer/subscription IDs and SEPA mandate references (UMR).
- **Webhook signing keys** rotated per [ADR-0038](0038-secrets-rotation-policy.md) at the standard 180-day cadence.
- **GDPR / DELETE /v1/me cascade**: subscription cancellation + card detachment + customer deletion in Stripe, in that order. Stripe cooperates with right-to-erasure within their data-retention policies (which may keep tax-relevant data longer per their tax obligations — disclosed in our privacy policy).

### Failure posture

Subscription billing is **primary** ([ADR-0006](0006-fail-open-for-auxiliary-systems.md)) — losing a subscription event must not silently lose revenue. Failures fail-closed:

- Webhook signature invalid → 403, no state change, alert.
- Webhook event for unknown subscription → log, alert; investigate before processing (could be cross-environment leak).
- Reconciliation drift detected → alert, do not auto-resolve; admin reviews.
- Provider API down at booking time when membership coverage is required → user is told "billing system temporarily unavailable, please retry"; no fall-through to drop-in (which would silently double-charge if membership was covering).

### Stub providers

Razorpay and Cashfree subscription stubs follow the [ADR-0015](0015-payment-provider-abstraction.md) `MockPaymentProvider` precedent — they raise `NotImplementedError` on every method, documented as "implementation pending Phase B." This makes the architectural intent visible and prevents silent fallback to a half-working integration.

## Consequences

**Easier:**
- Recurring revenue handling lands in a mature, battle-tested system (Stripe).
- Per-location provider selection from [ADR-0015](0015-payment-provider-abstraction.md) extends naturally.
- Pause / cancellation / dunning / proration all delegate to Stripe.
- MRR / CAC / LTV analytics gain clean primitives.

**Harder:**
- Webhook handler is now critical-path for revenue — failure modes need careful coverage (replay, signature, idempotency).
- Mid-cycle change UX is genuinely complex; admin and customer UI both need careful flows.
- Stripe Customer Portal vs custom UI split needs maintenance discipline (don't duplicate, don't diverge).
- Razorpay and Cashfree subscription implementations are real work for Phase B; documented stubs prevent surprise.
- SEPA Direct Debit settlement window (2-5 business days) and 8-week chargeback window introduce dunning timing and revenue-recognition wrinkles that pure-card billing avoids.

## Alternatives considered

### Build subscription billing from scratch

Tempting for vendor-lock minimisation. Realistic effort: 6+ months for a multi-currency, multi-jurisdiction, retry-aware system at production quality. Rejected for launch — Stripe's primitives are too good to skip. **Rejected.**

### Use Stripe one-shot payments for "subscriptions" via a cron job that charges monthly

Doesn't handle failed-payment retries, doesn't integrate with Stripe Tax, doesn't surface in customer portal, makes proration impossible. The thing-that-isn't-Stripe-Subscriptions is always worse. **Rejected with prejudice.**

### Use Chargebee / Paddle as a Stripe wrapper

Adds a vendor on top of a vendor with extra cost. Worth considering at scale (Chargebee adds dunning sophistication and revenue-recognition); not worth at launch tier where Stripe Smart Retries is enough. **Deferred** with explicit re-evaluation at $1M ARR.

### Customer Portal for everything (including pause / cancel)

Loses our policy-enforcement layer (minimum-term blocks, pause-day caps, location-scope validation). Cancellation through Stripe portal would let a user cancel mid-minimum-term unblocked. Hybrid (our policy UI + Stripe portal for payment-method only) preserves our domain rules. **Rejected** as the sole UI strategy.

### Skip yearly plans; only monthly

Yearly plans are the highest-LTV, lowest-churn segment. Skipping is a major revenue gap. Easy to support (Stripe Price with `recurring.interval='year'`). **Rejected.**

### Pause via "skip a month" pricing instead of Stripe pause

Stripe pause cleanly halts billing, preserves customer state, and resumes deterministically. Hand-rolled "skip a month" (insert credit, advance period boundary) gets messy with proration and tax. **Rejected** in favour of Stripe-native pause.
