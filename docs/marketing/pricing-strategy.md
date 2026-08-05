# Pricing strategy

**Language:** English · [Русский](pricing-strategy.ru.md)

## Pricing philosophy

SportLegion is a **B2B2C SaaS** with two pricing surfaces:

1. **Operator subscription** — what tenant gym/studio operators pay us monthly per location + per active member
2. **End-member pricing** — what end members pay the operator (we don't set this; we provide the tools to manage it)

This document covers (1). Operator-side pricing for end members is operator-controlled per their business model.

## Per-region tier strategy

### US (USD)

| Tier | Monthly | Annual prepay | Per-member-active | Notes |
|---|---|---|---|---|
| Starter | $99 | $990 (-17%) | $0.50 | Single location, ≤200 members |
| Growth | $299 | $2,990 | $0.40 | Up to 5 locations, ≤2000 members |
| Scale | $799 | $7,990 | $0.30 | Up to 25 locations, unlimited members |
| Enterprise | Custom | Custom | Custom | 25+ locations, dedicated success manager |

Annual prepay discount permitted (no RBI ₹15k cap concern).

### EU (EUR) — covers Paris / Berlin / Rome launch tenants

| Tier | Monthly | Annual prepay | Per-member-active | Notes |
|---|---|---|---|---|
| Starter | €89 | €890 (-17%) | €0.45 | Single location, ≤200 members; VAT-inclusive |
| Growth | €269 | €2,690 | €0.36 | Up to 5 locations, ≤2000 members |
| Scale | €699 | €6,990 | €0.27 | Up to 25 locations, unlimited members |
| Enterprise | Custom | Custom | Custom | 25+ locations |

**EU-specific notes**:

- **VAT-inclusive display** per [ADR-0108](../adr/0108-per-region-pricing-policy.md). VAT rates differ per launch country: **France 20%**, **Germany 19%**, **Italy 22%** — the displayed price stays uniform in EUR, the VAT line on the invoice reflects the operator's country of registration.
- **14-day cooling-off period** uniform across EU per consumer-protection rules.
- **Payment methods**: Stripe Subscriptions with **SEPA Direct Debit enabled across all three EU launch locations** per [ADR-0068](../adr/0068-subscription-billing.md). Per-location default: SEPA-default in Berlin (Lastschrift cultural norm), cards-default with SEPA co-equal in Paris (prélèvement automatique) and Rome (SDD/RID). Operator-side B2B invoicing follows local invoicing conventions (Pflichtangaben in DE, mention obligatoires in FR, fattura requirements in IT).
- **Cost advantage of SEPA**: 0.1-0.3% fee vs 1-3% for cards — meaningfully changes margin at Growth+ tier; Berlin tenants benefit most.

### UK (GBP)

[ADR-0108](../adr/0108-per-region-pricing-policy.md) requires GBP for UK-resident customers, and `en-GB` is a Tier-1 locale ([ADR-0116](../adr/0116-i18n-architecture.md)), so the UK cannot be served out of the EUR table.

| Tier | Monthly | Annual prepay | Per-member-active | Notes |
|---|---|---|---|---|
| Starter | £79 | £790 (-17%) | £0.39 | Single location, ≤200 members; VAT-inclusive |
| Growth | £239 | £2,390 | £0.31 | Up to 5 locations, ≤2000 members |
| Scale | £619 | £6,190 | £0.23 | Up to 25 locations, unlimited members |
| Enterprise | Custom | Custom | Custom | 25+ locations |

**UK-specific notes**:

- **VAT-inclusive display at 20%**, same convention as the EUR table.
- **No SEPA.** The UK left the single euro payments area's direct-debit convenience for GBP; Bacs Direct Debit is the equivalent rail and carries its own mandate lead time. Card-default with Bacs offered at Growth+ where the margin justifies the setup.
- **Not a launch geography.** These tiers exist so a UK enquiry has an answer in its own currency, not because a UK launch is scheduled. The numbers are anchored to the EUR table at prevailing rates and are the first thing to re-derive if the UK becomes a real motion.

### IN (INR) — most distinctive

| Tier | Monthly | Quarterly | Annual (one-time charge) | Per-member-active | Notes |
|---|---|---|---|---|---|
| Starter | ₹2,499 | ₹6,999 | ₹24,999 (one-time) | ₹15 | Single location, ≤500 members; GST-inclusive |
| Growth | ₹7,999 | ₹22,999 | ₹89,999 (one-time) | ₹12 | Up to 5 locations, ≤3000 members |
| Scale | ₹14,999 | (n/a — quarterly only above this) | (n/a) | ₹9 | Up to 25 locations; **note: ₹14,999 is just under RBI ₹15k cap, deliberate** |
| Enterprise | Custom | Custom | Custom | Custom | 25+ locations |

Critical India-specific design points:

- **Scale tier monthly = ₹14,999** — deliberately under the ₹15,000 RBI AFA cap per [ADR-0093](../adr/0093-india-payment-providers.md), so silent UPI AutoPay debits work without per-charge OTP
- **No auto-renewing annual subscription above cap** — annual is a **one-time charge** for the 12-month service term, not a recurring auto-debit
- **Quarterly is the sweet-spot tier** culturally in India (Cult.fit pattern); featured prominently
- **Growth and Scale quarterly cross the AFA cap, knowingly.** ₹22,999 is above ₹15,000, so every quarterly debit at that tier carries an OTP step rather than clearing silently ([ADR-0093](../adr/0093-india-payment-providers.md) §AFA threshold). The alternative — pricing quarterly under ₹15,000 — would put the quarterly tier below the monthly one times three, which is not a discount but a mispricing. Four authenticated debits a year is the accepted cost; the monthly tiers stay under the cap precisely so the frictionless path remains available to anyone who wants it
- **Per-member fees land on the same debit.** Growth at ₹7,999 plus ₹12 × 3,000 members is ₹43,999 on one charge — well above the cap regardless of billing period. AFA applies to the debit, not the base tier, so any account with meaningful member volume authenticates each charge
- **GST-inclusive display** per [ADR-0102](../adr/0102-gst-oidar-compliance-india.md); operator sees the all-in price
- **18% IGST** added to Enterprise custom pricing on invoice

## Pricing dimensions explained

### Per-location

Reflects the operator's deployment scale. Adding a location is a clear discrete step both in operator's business and in the platform's service-delivery cost.

### Per-active-member

A member is "active" if they have ≥1 booking in the trailing 30 days. Inactive members don't count toward the cap. This aligns the price with the platform's actual usage cost (compute, storage, AI inference, notification delivery).

### Why both axes

A 5-location chain with 200 members uses different infrastructure than a 1-location boutique with 5000 members. Single-axis pricing (per-location only or per-member only) misaligns with cost.

### Annual discount calibration

~17% off annual = ~2 months free. Industry-standard for SaaS; signals commitment without being aggressive.

## Free trial

Standard 14-day free trial across all regions. Operator submits payment method at trial start (not pay-then-trial); auto-converts at trial end unless cancelled.

For India: trial-end conversion respects ₹15k cap; same monthly tier as during trial unless operator explicitly upgrades.

## Add-ons (cross-region, in-product)

| Add-on | Price | Notes |
|---|---|---|
| Premium AI assistant (Sarvam tier IN, larger model US/EU) | +20% on tier | Extra AI inference allowance |
| Advanced analytics (additional warehouse marts, custom reports) | +$50/mo (or local equivalent) | Tier 2 dashboards |
| Multi-currency settlement | $99/mo | For operators serving global members |
| White-label web frontend | $200/mo | Custom domain, branding |
| Dedicated CSM | $500/mo | Scale+ tiers only |

## Discounts and promotions

- **Referral**: operator-referred operator gets 1 month free; referrer gets 1 month free
- **Annual prepay**: ~17% as documented above
- **Multi-tenant family**: a parent organisation (e.g. franchise group) with N franchisees gets stepped discount per franchisee
- **Pilot pricing**: first 10 operators per region pay 50% for 6 months in exchange for case-study collaboration
- **Industry partnerships**: discount for members of partner industry associations (IHRSA, EuropeActive, etc.)

## Pricing change discipline

- Pricing changes require approval from product + finance + legal
- Existing operators grandfathered for 12 months on price increases (per [ADR-0108](../adr/0108-per-region-pricing-policy.md) framework)
- Pricing tier deletion requires 90-day notice
- Per-region pricing reviewed quarterly against competitor pricing + own unit economics

## Pricing display rules

- **Always show local currency** based on operator's billing region
- **Always show all-in price** (tax-inclusive where regulator-required: VAT in EU, GST in IN)
- **Always show monthly equivalent** when annual is highlighted (transparency)
- **Never use deceptive "from $X" pricing** — show the real tier ladder

## See also

- [ADR-0009: Pricing model](../adr/0009-pricing-model.md)
- [ADR-0063: Visit and membership pricing](../adr/0063-visit-and-membership-pricing.md)
- [ADR-0068: Subscription billing](../adr/0068-subscription-billing.md)
- [ADR-0093: India payment providers + UPI AutoPay + RBI ₹15k cap](../adr/0093-india-payment-providers.md)
- [ADR-0102: GST/OIDAR compliance for India](../adr/0102-gst-oidar-compliance-india.md)
- [ADR-0108: Per-region pricing policy framework](../adr/0108-per-region-pricing-policy.md)
- [channel-matrix.md](channel-matrix.md) — pricing-page channel placement
- [gtm-playbook-us.md](gtm-playbook-us.md) / [eu](gtm-playbook-eu.md) / [in](gtm-playbook-in.md) — pricing positioning per region
