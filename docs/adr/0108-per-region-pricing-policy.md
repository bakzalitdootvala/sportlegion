# 0108. Per-region pricing policy and payment constraints framework

- **Status:** Proposed
- **Date:** 2026-05-16
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-16 — Proposed (formalises the pluggable pricing-policy framework that emerges from the India region's distinctive RBI ₹15k recurring-payment cap; designed to extend to other regions as their constraints are introduced).

## Context

Different regions have different payment-rule constraints that affect what subscription pricing the platform can offer:

- **India**: RBI's e-mandate cap requires Additional Factor Authentication (OTP) on every recurring charge above **₹15,000**. Below: silent debit. Annual prepaid subscriptions above this threshold create per-cycle UX friction.
- **EU**: 14-day right of withdrawal for distance contracts — **Consumer Rights Directive 2011/83/EU Art. 9, not GDPR** (GDPR is data protection and says nothing about refunds). Important carve-out we must encode rather than over-refund: **Art. 16(l) exempts services tied to a specific date or period of performance in the leisure sector** — a booked class or session is exactly that, so the withdrawal right does not attach to individual bookings. It attaches to the *subscription* contract
- **US**: state-by-state variance — California requires automatic-renewal disclosure with prominent UI; some states require easy-cancellation (Click-to-Cancel proposed federal rule)
- **Future jurisdictions**: each likely brings its own constraint set

Hardcoding region-specific rules in the payment service tangles its core. Every new region or rule change requires touching the same files. The right pattern is a **pluggable validator framework**: each region implements a `PricingPolicyValidator` that takes a pricing proposal and returns an accept/reject + structured constraint feedback.

## Decision

**Per-region pricing rules and payment constraints are implemented via a pluggable `PricingPolicyValidator` framework. Each region has its own validator. Concrete rule values are configuration-driven via a `RegionalPaymentConstraints` config object.**

### Architectural placement

In `sportlegion_payments`:

```
sportlegion_payments/
├── pricing/
│   ├── policy/
│   │   ├── validator.py            # PricingPolicyValidator base interface
│   │   ├── india_validator.py      # IN-specific (RBI ₹15k cap, etc.)
│   │   ├── eu_validator.py         # CRD 14-day withdrawal, PSD2 SCA, etc.
│   │   ├── us_validator.py         # CCPA, state rules
│   │   └── default_validator.py    # baseline checks (currency, positive amount)
│   └── constraints/
│       ├── india.yaml              # IN constants
│       ├── eu.yaml                 # EU constants
│       └── us.yaml                 # US constants
```

### Validator interface

```python
class PricingPolicyValidator(ABC):
    @abstractmethod
    def validate(self, proposal: PricingProposal) -> ValidationResult: ...

class ValidationResult:
    accepted: bool
    rejections: list[Rejection]   # rule name + reason + suggested_fix
    warnings: list[Warning]
    transformed: PricingProposal | None  # if validator suggests a modified proposal
```

### India validator rules

`india_validator.py` enforces (loaded from `india.yaml`):

- **Recurring charge cap**: `single_recurring_charge_max_inr <= 15_000` for AFA-free path
  - If above: validator rejects with suggested transformation (split into monthly plans)
- **Currency**: must be INR for IN-resident customers
- **GST display**: subscription prices shown to IN B2C customers must include GST in displayed price (per consumer-protection norms); validator confirms `include_tax_in_displayed_price=true`
- **Pricing tier minimum**: minimum subscription value ₹99/month (configurable; below this, payment-provider transaction fees exceed margin)
- **Pause / freeze**: per [ADR-0106](0106-membership-freeze-pause.md) tenant pause rules respected

### EU validator rules

`eu_validator.py` enforces:

- **Cooling-off disclosure**: subscription terms must show 14-day cooling-off period explicitly
- **Currency**: must be EUR for EU-resident customers (or GBP for UK; PLN for PL; etc. per country)
- **VAT display**: prices include VAT for B2C; show net for B2B
- **PSD2 SCA**: any transaction triggering Strong Customer Authentication has UX flow validated

### US validator rules

`us_validator.py` enforces:

- **California auto-renewal**: governed by the Automatic Renewal Law as **rewritten by AB 2863 (operative 1 July 2025)** — not the older SB 313 (2017). AB 2863 adds affirmative consent to the renewal terms specifically, annual renewal reminders, clear-and-conspicuous notice of any material price or service change, and a cancellation path at least as easy as sign-up ("click to quit"), including a voice-equivalent where sign-up was by voice
- **Easy cancellation**: cancellation flow no harder than the sign-up flow. The binding source is **state law, not federal** — the FTC's Negative Option Rule (16 CFR Part 425) was finalised in Oct 2024 and then **vacated in its entirety by the Eighth Circuit on 8 July 2025** (*Custom Communications v. FTC*), so it never took effect; the FTC sent a fresh ANPRM to OIRA in Jan 2026. We implement to California's AB 2863 requirement, which is in force, and the design satisfies a revived federal rule if one lands
- **State-specific tax**: applied based on user's state
- **Currency**: must be USD

### Pricing proposal flow

When a tenant operator (via admin) creates a subscription pricing tier:

1. Admin UI submits `PricingProposal` (tier name, amount, currency, billing frequency, target user-region)
2. `sportlegion_payments` selects validator(s) by target region
3. Validators run; combined `ValidationResult` returned
4. If `accepted=true`: pricing tier saved
5. If `accepted=false`: errors + suggested fixes returned to admin UI
6. If `transformed != null`: optionally accept the transformed proposal (e.g. annual ₹20k → 12× monthly ₹1,667)

### Per-tenant pricing variants

A tenant operating in IN + EU + US has three pricing-tier sets:

- IN tier: monthly ₹1,499 (under ₹15k cap, INR, GST-inclusive)
- EU tier: monthly €19.99 (EUR, VAT-inclusive)
- US tier: monthly $24.99 (USD, no built-in tax)

Linked by a logical "Standard plan" identifier; presented to user based on their `home_region`.

### Configuration evolution

Constraints in YAML files updated as regulations change. Example transition: if RBI updates the ₹15k cap to ₹20k:

1. Update `india.yaml` constant
2. Re-run validator over existing pricing tiers
3. Tenants can opt to update their pricing (now able to offer larger recurring charges)
4. ADR-0093 ADR (India payment providers) updated with revision note

### Annual subscriptions strategy

For regions where RBI-style caps apply (India), annual prepaid pricing is offered as **one-time charge**, not as auto-renewing subscription. User pays ₹15,000 upfront; service term is 12 months; at end of term, auto-prompt to renew (manual flow, not silent recurring).

For regions without such caps (EU, US), annual auto-renewing subscription is permitted as one of the pricing tier options.

### A/B-friendly architecture

Pricing experiments per [ADR-0107](0107-marketing-service-bounded-context.md) marketing service can vary tiers within validator-allowed bounds. Validator runs on every variant; experiments cannot accidentally violate regulatory constraints.

### Error UX

When validation fails, the admin UX surfaces structured errors:

> **Pricing tier rejected for IN region.** ₹20,000 annual subscription exceeds RBI's ₹15,000 recurring charge cap.
> 
> **Suggested alternatives**:
> - Offer this as one-time charge (12-month service term, no auto-renewal)
> - Split into 12 monthly charges of ₹1,667 each
> - Use 6-month subscription at ₹10,000 (under cap)

This makes the constraint surface educational, not just obstructive.

## Consequences

**Easier:**

- **Region-specific rules don't tangle the core** — payment service stays clean; rules live in dedicated validators
- **New jurisdictions add cleanly** — Brazil tomorrow? Add `br_validator.py` and `br.yaml`; payment core untouched
- **Pricing experiments safe-by-default** — A/B variants can't violate rules (validator catches at proposal time)
- **Operator UX educational** — when a pricing tier is rejected, the operator learns *why* and gets actionable alternatives

**Harder:**

- **Validator framework adds abstraction** — straightforward but real complexity vs hardcoded checks
- **YAML constants need maintenance** — when regulations change, constants need timely updates; ownership clarity (DPO + finance + engineering) matters
- **Per-region tier proliferation** — tenant operating in 3 regions has 3× the pricing tiers to manage; admin UX must handle this gracefully
- **Cross-region equivalence** — "Standard plan" in IN ≠ EU in absolute price; needs price-equivalence model (rough purchasing-power adjustment) for analytics

## Alternatives considered

### Hardcode rules in payment service

Decision rejected — every regulation change touches the same files; new region adds tangled `if region == "IN":` branches.

### Single validator with switch statement

Decision rejected — same anti-pattern as hardcoding, just in one file. Pluggable validators are cleaner.

### Outsource to a billing-platform vendor (Stripe Billing, Chargebee, Recurly)

Decision rejected — what these validators encode is regulatory (RBI's ₹15k AFA threshold, the CRD 14-day withdrawal right, US auto-renewal disclosure), not billing mechanics. A billing platform's rule engine covers proration, dunning, and tax; it does not answer "is this price legal in this jurisdiction", and the answer has to be available before a plan is offered, not at charge time. Real production deployment could still adopt a vendor; the validator framework remains a useful contract layer even if individual validators delegate to a vendor's rule engine.

### Per-tenant overrides without region templates

Decision rejected — would force every tenant operator to know all regulations of every region they operate in. Regional defaults with tenant override is the right balance.

## See also

- [ADR-0009](0009-pricing-model.md) — pricing model fundamentals
- [ADR-0015](0015-payment-provider-abstraction.md) — payment provider abstraction
- [ADR-0021](0021-compliance-posture.md) — compliance framing across regions
- [ADR-0034](0034-feature-flags-progressive-delivery.md) — feature flags including `pricing_validator_strict`
- [ADR-0063](0063-visit-and-membership-pricing.md) — visit/membership pricing primitives
- [ADR-0068](0068-subscription-billing.md) — subscription billing engine
- [ADR-0087](0087-multi-region-data-residency.md) — `home_region` drives validator selection
- [ADR-0093](0093-india-payment-providers.md) — RBI ₹15k cap details
- [ADR-0102](0102-gst-oidar-compliance-india.md) — GST display requirements
- [ADR-0106](0106-membership-freeze-pause.md) — pause-aware tier validation
- [ADR-0107](0107-marketing-service-bounded-context.md) — A/B experiments respect validator bounds
