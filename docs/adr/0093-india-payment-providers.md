# 0093. India payment providers — Razorpay primary, Cashfree secondary, UPI AutoPay first-class

- **Status:** Proposed
- **Date:** 2026-05-01
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-01 — Proposed (aligns the [ADR-0015](0015-payment-provider-abstraction.md) provider abstraction with India's specific payment-rail realities).

## Context

India is the third region in the active-active deployment topology. This requires concrete payment-provider selection for India, integrated with the existing pluggable provider abstraction in [ADR-0015](0015-payment-provider-abstraction.md) and the subscription billing model in [ADR-0068](0068-subscription-billing.md).

Three realities shape the decision:

1. **UPI dominance.** India's Unified Payments Interface, operated by NPCI (National Payments Corporation of India), processed ~625 million transactions per day on average across CY2025 (228.3bn for the year per NPCI), rising to ~698M/day by December — a volume comparable to Visa's global processed throughput but not ahead of it: VisaNet processed 257.5bn transactions in FY2025 (~706M/day), and UPI's December run-rate of ~698M/day still sits just below Visa's most recent quarter (~736M/day). UPI grows far faster (+29% YoY against Visa's +10%), so a crossover during 2026 is plausible — it has not happened yet. Approximately **80% of digital payment volume in India flows through UPI**, not cards. A payment integration for India that treats UPI as "another payment method" instead of as the primary rail is misaligned with the market.

2. **RBI recurring-payment rules.** The Reserve Bank of India's e-mandate framework (updated 21 April 2026) requires Additional Factor Authentication (OTP) on every recurring charge above **₹15,000**. Below that threshold, silent debits are permitted after one-time AFA at mandate setup. Subscription pricing must respect this ceiling or accept material UX friction.

3. **Provider failure modes.** India's payment infrastructure includes scheduled RBI mandate downtime windows, NPCI maintenance windows, and bank-specific UPI outages. Single-provider deployments suffer noticeably more visible outages than multi-provider deployments. Real Indian SaaS teams routinely run two providers behind an abstraction.

The provider landscape evaluated:

- **Razorpay** — the reference Indian Stripe-equivalent. Documentation and SDK quality on par with Stripe, native Subscriptions API, clean UPI AutoPay integration, hosted checkout + S2S, dedicated dashboard, holds a PA-CB licence (December 2025) for cross-border. Pricing: standard MDR ~2% on cards and netbanking, **negotiable down to ~1.5-1.75% at volume**; **0% on domestic UPI**, and that zero is **statutory, not commercial** — §10A of the Payment and Settlement Systems Act 2007 (inserted by Act 23 of 2019, w.e.f. 1 Nov 2019) bars any bank or system provider from imposing, directly or indirectly, a charge on payer or beneficiary for the prescribed electronic modes — Rule 119AA prescribes **BHIM-UPI, BHIM-UPI QR and RuPay debit**, MDR-free since 1 January 2020. The turnover threshold in §269SU (now **§187, Income-tax Act 2025**) governs only *who must offer* the facility, not who benefits: zero MDR applies to UPI P2M **regardless of merchant turnover**. Razorpay holds final RBI Payment Aggregator authorisation and is therefore a system provider bound by §10A. A pricing validator must treat any non-zero UPI MDR as invalid rather than configurable.

  Three caveats worth carrying into the pricing model. **(a)** Razorpay levies a separate **platform fee on UPI**, which it argues sits outside MDR — so a merchant's all-in UPI cost is not zero even though MDR is. Whether such a fee is caught by §10A's "directly or indirectly" wording appears unadjudicated. **(b)** Two genuine MDR exceptions exist: PPI-wallet-funded UPI above ₹2,000 (0.5-1.1% interchange since 1 April 2023) and RuPay credit-card-on-UPI above ₹2,000. **(c)** As of **August 2026** the Taxation and Other Laws (Amendment) Bill 2026 proposes replacing §10A's blanket prohibition with a power to notify which modes stay exempt — introduced, not passed. Zero MDR is current law; re-check before relying on it. T+1 settlement.
- **Cashfree** — strong recurring billing, true instant payouts (versus Razorpay's T+1), slightly leaner SDK ecosystem. ~1.9% cards, 0% UPI. Compatible API surface; viable as second-source.
- **PayU India** — mature recurring billing, best for negotiated enterprise rates at large scale. Developer experience clunkier than Razorpay.
- **Paytm Business** — Subscriptions API exists but consumer-app-first; weaker SaaS documentation; less suitable as primary.
- **PhonePe Business** — UPI-native; weakest for card subscriptions.

## Decision

**Razorpay is the primary payment provider for India tenants. Cashfree is integrated as a secondary adapter behind the existing `PaymentProviderAbstraction` from [ADR-0015](0015-payment-provider-abstraction.md). UPI is a first-class payment rail, not a side option.**

### Multi-provider routing

- **Default routing per Indian tenant**: Razorpay for all flows.
- **Failover routing**: on Razorpay outage detection (circuit-breaker open per [ADR-0008](0008-timing-and-ttl-constants.md)), routing falls through to Cashfree for the same flow. The customer-visible experience is unchanged; the provider header is invisible to the user.
- **Tenant-level provider preference**: a tenant can override the default — opt to prefer Cashfree (e.g. for instant payouts to operator), opt out of failover (single-provider posture).
- **Operator visibility**: dashboard surface in `sportlegion_payments` admin shows current provider, health status, and recent failover events.

### UPI AutoPay as primary recurring rail

UPI AutoPay (NPCI rails since 22 July 2020) is the **default recurring payment instrument for Indian tenants**. Card-based subscriptions remain available as opt-in or fallback.

Operational rules per the NPCI specification:

- **Mandate creation** via Razorpay's Subscriptions API: merchant calls Create Mandate; user approves with UPI PIN once; PSP debits per schedule.
- **AFA threshold**: ₹15,000 per charge. Above this — OTP required at every debit.
- **Pricing strategy implication** (covered in detail in [ADR-0108](0108-per-region-pricing-policy.md)): Indian subscriptions designed under the ₹15k cap by structuring as monthly billing rather than annual lump-sum. Operators wanting annual pricing can offer it as a single one-time charge, not as an auto-renewing subscription.
- **AutoPay debit windows** (effective 1 August 2025): debits run only in non-peak windows; maximum 4 attempts per cycle (1 + 3 retries). Dunning logic in `sportlegion_payments` respects this — no aggressive retry beyond the 4-attempt ceiling.
- **Pre-debit notification**: ≥24h before each charge, merchant-name + amount + debit-date sent to user. User can opt out before debit.

### Card-based subscriptions

For users who prefer cards, Razorpay's Subscriptions API handles card mandates via the same network-tokenisation flow that satisfies the RBI Card-on-File rule (raw PAN cannot be stored regardless of consent; tokens via provider-managed network tokenisation).

PCI-DSS scope: **SAQ A**. All card-data collection happens on Razorpay-hosted fields (or hosted checkout); the platform never touches PAN.

### International cards

Razorpay supports cross-border card acceptance (100+ countries, SWIFT/SEPA/ACH). For Indian tenants accepting payments from foreign customers (e.g. tourists booking sport facilities while travelling), card-based flow handles this transparently. UPI is India-resident-only.

### Webhook handling

Both Razorpay and Cashfree provide at-least-once webhook delivery with retry. The platform's webhook handler:

- **Idempotent on provider event ID** — `x-razorpay-event-id` for Razorpay, `cf_event_id` for Cashfree
- **HMAC verification** at handler entry — webhook secrets stored in Vault, rotated quarterly per [ADR-0038](0038-secrets-rotation-policy.md)
- **Structured persistence** — webhook event stored to `sportlegion_payments_db.webhook_journal` with `(provider, event_id, received_at)` unique constraint; processing is asynchronous from receipt
- **24h auto-disable monitoring** — Razorpay disables a webhook endpoint after 24h of consecutive failures; the platform alerts before that threshold via observability metric `payment_webhook_failure_streak_seconds`

### Reconciliation

Daily reconciliation Airflow DAG (Phase 24, see [ADR-0085](0085-airflow-data-pipeline-orchestration.md)):

- Pulls Razorpay + Cashfree settlement reports
- Compares against `sportlegion_payments_db.charge_ledger` rows
- Flags drift > 0.01% by raising `payment.reconciliation.drift_detected.v1` event
- Targets the SLO defined in [docs/quality-targets.md](../quality-targets.md): provider-ledger ↔ platform-ledger drift ≤ 0.01% by daily reconciliation

### Settlement and refunds

- **Settlement timing**: Razorpay T+1 to operator bank account; Cashfree instant payout option for operators that pay extra
- **Failed-transaction reversal** per RBI's Turn Around Time circular (DPSS.CO.PD No.629/02.01.014/2019-20, effective 15 Oct 2019). The TAT is **per instrument, in calendar days**, not a single uniform window: UPI funds transfer auto-reversal by **T+1**, UPI merchant payment by **T+5**, IMPS **T+1**, card-to-card **T+1**, PoS / card-not-present **T+5**, ATM **T+5**, NACH **T+1**, prepaid-instrument on-us **T+1**. Failure to meet the TAT carries **flat compensation of ₹100 per day of delay, credited suo moto** — not penal interest, and not something the customer has to claim; the circular calls the TAT "the outer limit for resolution". Note the circular's escalation route names the Banking Ombudsman, since replaced by the **Reserve Bank – Integrated Ombudsman Scheme 2021**. Note the scope boundary: this circular governs *failed* transactions. Merchant-initiated refunds of *successful* payments sit under contract and the PA/PG guidelines, and are a separate policy
- **Refund routing**: refunds always go through the same provider that processed the original charge — cross-provider refund is not supported

### Disputes and chargebacks

Standard dispute flow:
- Day 1-7: dispute raised by customer
- Day 8-30: issuer review
- Day 31-60: merchant evidence submission
- Day 61-120: resolution / arbitration

`sportlegion_payments` integrates with both providers' dispute APIs to:
- Receive dispute notifications via webhook
- Surface dispute state in admin dashboard
- Submit evidence (booking records, customer correspondence) via API
- Publish `dispute.opened.v1` and `dispute.resolved.v1` events for staff notification

### What's explicitly out of scope

- **Wallet products** — the platform does not hold customer funds; all money flows through external providers. Avoiding wallet status keeps the platform out of RBI Payment Aggregator licensing scope.
- **WhatsApp Pay for SaaS billing** — WhatsApp Pay (UPI inside WhatsApp; cap lifted Dec 2024 by NPCI) is fine for one-tap booking payments, not for recurring subscription billing. Subscriptions go through Razorpay/Cashfree.
- **Cryptocurrency** — out of scope, but not because it is banned. The RBI's 2018 banking-services circular was **set aside by the Supreme Court in March 2020** (*Internet and Mobile Association of India v. RBI*), and virtual digital assets are now affirmatively regulated: **30% on transfer** (§194(1), Table Sl. No. 4 of the **Income-tax Act 2025** — formerly §115BBH of the 1961 Act, repealed with effect from 1 April 2026), **1% TDS** (§393(1), Table Sl. No. 8(vi); formerly §194S), and VASPs are **PMLA reporting entities** with mandatory FIU-IND registration (S.O. 1072(E), 7 March 2023). The accurate reason for exclusion is narrower: VDAs are not legal tender, and no VDA-based arrangement is an **authorised payment system under §4 of the Payment and Settlement Systems Act 2007** — so none can serve as a settlement rail.

## Consequences

**Easier:**

- **Native UPI flow** for the vast majority of Indian users — the provider abstraction matches the market reality.
- **Resilience to single-provider outages** via Razorpay → Cashfree failover; a provider at 99.9% availability leaves ~43 minutes of expected monthly downtime; a second provider covering that window brings the payment path's exposure down to the failover-detection time, on the order of a minute per incident.
- **PCI-DSS scope minimised** — SAQ A posture via hosted fields; the platform's compliance footprint shrinks.
- **Real Indian operator UX** — subscription billing under ₹15k cap means silent monthly debits without OTP friction; this matches what Indian users expect from Cult.fit / similar platforms.

**Harder:**

- **Two provider integrations to maintain**, not one. SDK upgrades, API deprecations, webhook schema changes — both surfaces tracked in upgrade rotations.
- **Provider-specific webhook semantics** — event taxonomies differ; the abstraction layer normalises but maintenance is per-provider.
- **Pricing model constrained** — annual prepaid subscriptions become awkward in India under the ₹15k cap. Mitigated by structuring as one-time charge or as 12-month monthly subscription. See [ADR-0108](0108-per-region-pricing-policy.md).
- **Reconciliation complexity** doubles — daily reconciliation must compare two provider ledgers against one platform ledger. Airflow DAG handles this, but the operational burden is real.

## Alternatives considered

### Single-provider Razorpay only

Decision rejected — single SPOF on payment infrastructure for the most active payment market on the platform is unacceptable given known RBI/NPCI/bank outage patterns. Operational reliability cost outweighs the integration-simplicity benefit.

### PayU India as primary

Decision rejected — developer experience materially worse than Razorpay; documentation and SDK support tier-2; pricing only competitive at large negotiated scale that doesn't apply at this tier.

### Paytm Business as primary

Decision rejected — Subscriptions API exists but consumer-app-first design; weaker S2S documentation; weaker for B2B SaaS billing.

### PhonePe Business as primary

Decision rejected — strong on UPI but weak on card subscriptions; would force card-based flow through a secondary provider, increasing complexity.

### International providers (Stripe, Adyen, Checkout.com) for India

Decision rejected — these providers route Indian payments through international rails, missing native UPI integration entirely. UPI is the dominant rail; no major international provider has first-class UPI support equivalent to Razorpay.

### NPCI direct integration

Decision rejected — would require Payment Aggregator licence from RBI, holding customer funds in transit. This is a sponsor-bank-and-PA-licence project, far outside the scope of a SaaS platform. Razorpay/Cashfree are licensed PAs; the platform inherits their compliance umbrella by routing through them.

## See also

- [ADR-0008](0008-timing-and-ttl-constants.md) — circuit breaker thresholds for provider failover
- [ADR-0015](0015-payment-provider-abstraction.md) — pluggable payment provider abstraction (this ADR is a concretion)
- [ADR-0038](0038-secrets-rotation-policy.md) — webhook secret rotation
- [ADR-0068](0068-subscription-billing.md) — subscription billing primitives
- [ADR-0085](0085-airflow-data-pipeline-orchestration.md) — reconciliation DAG hosting
- [ADR-0102](0102-gst-oidar-compliance-india.md) — GST invoicing on payment events
- [ADR-0108](0108-per-region-pricing-policy.md) — ₹15k-aware pricing rules
