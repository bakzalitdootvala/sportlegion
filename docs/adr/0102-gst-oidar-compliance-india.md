# 0102. GST / OIDAR compliance posture — India tax-aware invoicing in scope

- **Status:** Proposed
- **Date:** 2026-05-10
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-10 — Proposed (design pass for India region; the third-region addition surfaces India's distinctive tax-regime obligations on foreign-incorporated digital services).

## Context

Operating a SaaS in India triggers Goods and Services Tax (GST) obligations. Two facets matter for the platform:

1. **OIDAR classification.** Foreign-incorporated digital service providers — "Online Information and Database Access or Retrieval" services per Indian tax law — face a **zero registration threshold** for B2C transactions with Indian residents. The first INR billed to an Indian B2C customer triggers the obligation to register for GST, file monthly GSTR-5A returns, and remit collected tax. Domestic Indian businesses have a ₹20 lakh aggregate turnover threshold; foreign-incorporated SaaS does not.

2. **Invoice content requirements.** Indian GST invoices have ~21 mandatory fields, including HSN/SAC code (Service Accounting Code 998314 for software services), place-of-supply (state code that drives whether tax is split as CGST+SGST for intra-state or unified as IGST for inter-state), CGST + SGST or IGST line items shown explicitly, and sequential invoice numbering ≤16 characters. Penalty for missing/wrong HSN: ₹50,000.

In this deployment's context (architecture-first, no real users), the question is: do we *design and document* the GST/OIDAR posture, or do we *declare it out of scope* like 152-ФЗ (Russian data protection) is currently declared out of scope per [ADR-0021](0021-compliance-posture.md)?

The decision is to bring it **in scope**. Two reasons:

1. **Retrofitting tax structure into an invoice schema is expensive.** OIDAR carries a zero registration threshold — the obligation attaches at the first rupee billed to an Indian B2C customer. Place-of-supply, HSN/SAC codes, and sequential numbering are invoice-schema facts, and issued invoices are immutable records: a late fix cannot repair the history it should have covered. India is on the deployment matrix, so this is a live obligation, not a hypothetical one.

2. **The cost is moderate.** GST-aware invoice generation is well-understood: a tax-rate field on the `Invoice` line item, a place-of-supply derivation rule based on customer state, a CGST/SGST/IGST split routine, an HSN/SAC code on the SKU. The complexity is in the rules, not the implementation.

## Decision

**GST/OIDAR compliance is in scope. The platform's invoicing layer (in `sportlegion_payments`) generates GST-compliant invoices for Indian B2C transactions, derives place-of-supply correctly, applies CGST+SGST (intra-state) vs IGST (inter-state) split appropriately, and surfaces a monthly GSTR-5A summary for OIDAR filing.**

### Architectural placement

The GST logic lives in `sportlegion_payments`:

```
sportlegion_payments/
├── tax/
│   ├── jurisdiction.py         # IN-vs-non-IN routing per customer state
│   ├── india_gst.py            # CGST/SGST/IGST split, HSN, place-of-supply
│   └── invoice_format.py       # 21-field invoice rendering
```

### Invoice generation flow

On payment confirmation event (per [ADR-0093](0093-india-payment-providers.md)):

1. **Determine jurisdiction**: customer's `home_region` (per [ADR-0087](0087-multi-region-data-residency.md)) and customer's state (collected at registration for IN customers)
2. **If IN-resident customer**: GST applies; proceed to step 3
3. **Determine place of supply**:
   - **B2C IN customer**: place of supply = customer's state of residence
   - **B2B IN customer (with GSTIN)**: place of supply = customer's GSTIN-registered state
4. **Determine tax breakdown**:
   - **Intra-state** (customer's state == platform's place-of-supply state): CGST 9% + SGST 9% (total 18%)
   - **Inter-state** (different states): IGST 18%
5. **Apply HSN/SAC code**: SAC 998314 (information technology software services)
6. **Generate sequential invoice number**: 16-character format like `IN-2026-0501-000001` (region-year-month-serial)
7. **Persist invoice** to `sportlegion_payments_db.invoices` with all 21 fields populated
8. **Surface invoice** to customer via in-app PDF download + email link

### B2C vs B2B handling

For B2C transactions (most platform users):

- Customer self-declares as individual; no GSTIN required from them
- Platform charges 18% IGST or CGST+SGST per the place-of-supply rules
- Invoice generated under platform's GSTIN

For B2B transactions (operator-tenants paying for platform subscription):

- Tenant provides their GSTIN at onboarding (collected in tenant model)
- Reverse-charge mechanism applies under OIDAR rules: the tenant accounts for tax themselves; platform issues invoice without collecting tax
- Invoice marked `reverse_charge_applicable=true`; tax line shows ₹0 with reverse-charge note

### Place of supply for our specific cases

Since the platform itself is foreign-incorporated, our "establishment" for OIDAR purposes is treated specially:

- **Default place-of-supply for B2C IN service**: customer's state (per Section 13(12) of the IGST Act, the place of supply for OIDAR-class services is the location of the recipient)
- **Tax type**: always **IGST** (foreign supplier; treated as inter-state by default for OIDAR), simplifying the logic — no CGST+SGST split for OIDAR-classified foreign supplies

This single simplification reduces the implementation: every IN B2C invoice is **18% IGST** with state recorded for reporting purposes.

### State collection

Indian users provide state at registration:

- Drop-down with all 28 Indian states + 8 union territories
- Mandatory field for IN-flagged users (resolution from initial signup based on phone country code or self-declared region)
- Stored in `users.state_code` (per [ISO 3166-2:IN](https://en.wikipedia.org/wiki/ISO_3166-2:IN) codes like `IN-KA` for Karnataka, `IN-MH` for Maharashtra)

### GSTIN format and validation

Tenant operators in India provide GSTIN at onboarding:

- Format: `[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][A-Z0-9]Z[A-Z0-9]` (15 characters)
- First 2 digits: state code (validated against ISO state codes)
- Next 10 chars: PAN-format
- Position 13: entity code
- Position 14: always `Z`
- Position 15: checksum
- Format-validated at submission; live API validation against GST Network deferred (rate-limited public API; production would integrate)

### Monthly GSTR-5A automation

GSTR-5A filing is monthly under OIDAR. The platform's Airflow DAG (per [ADR-0085](0085-airflow-data-pipeline-orchestration.md)):

- Runs on the 5th of each month
- Aggregates IN B2C invoices from previous month from `sportlegion_payments_db.invoices`
- Produces `gstr-5a-{YYYY-MM}.json` summary in object storage
- Surfaces to platform admin (DPO + finance) for review and filing
- **Manual filing step**: actual submission to GST portal is a human action (the portal does not have a public API at scale); the automation produces a ready-to-paste summary

The DAG also produces:

- Invoice export (CSV) for the month
- Tax-collected total
- State-wise breakdown
- Reconciliation against payment provider settlement reports per [ADR-0093](0093-india-payment-providers.md)

### Penalty exposure modelling

GST violations carry concrete penalties:

- **₹50,000** for missing/incorrect HSN/SAC on invoice
- **10% of tax due** (minimum ₹10,000) for late filing
- **18% per annum** interest on unpaid tax
- Repeated violations: business banking restrictions, GSTIN suspension

Risk profile under platform: low if invoicing is correct; the architectural investment is to make correctness the default.

### What's *not* in scope

- **Income tax (corporate tax) implications** of operating in India — that's an entity-level / accounting concern, not platform-architecture. The platform produces the data; finance team uses it.
- **TDS (Tax Deducted at Source) on operator-side payouts** to facilities — would matter for marketplace settlement scenarios; not in scope as the platform doesn't hold operator funds (per [ADR-0093](0093-india-payment-providers.md), payment provider handles operator settlement directly)
- **Equalisation Levy (digital service tax)** — **abolished, not merged** — and the two levies sunset on *different triggers*, which matters if any legacy consideration is still in flight:
  - the **2%** levy on e-commerce supply or services (§165A, Finance Act 2016) does not apply to supply **made, provided or facilitated on or after 1 August 2024** (§165A(4), inserted by Finance (No. 2) Act 2024). The trigger is the **date of supply**, not the date of receipt — consideration received after that date for a supply made before it remains liable.
  - the **6%** levy on online advertising (§165) does not apply to consideration **received or receivable on or after 1 April 2025** (§165(3), inserted by Finance Act 2025). This one *is* receipt-based.

  Nothing replaced them and nothing was folded into income tax — both stayed a standalone charge under Chapter VIII of the Finance Act 2016 and were simply switched off. The knock-on is that the paired §10(50) income-tax exemption narrowed, so the same income now falls to be tested under ordinary income-tax rules (business income / royalty / FTS, significant economic presence). No filing concern for current scope
- **GST on operator-tenant subscription billing** for non-IN platform fees — handled under cross-border-services rules; scope-cap by business model decision

### Cross-references with ADR-0021 (compliance posture)

The broader compliance framing in [ADR-0021](0021-compliance-posture.md) is amended in this sweep to position GST/OIDAR alongside DPDP, GDPR, and CCPA in the triad compliance matrix. The high-level statement: "the platform demonstrates regulatory awareness across the EU + US + IN deployment, with GST/OIDAR as the IN-specific tax-regime element parallel to GDPR's privacy-regime element in the EU".

## Consequences

**Easier:**

- **OIDAR posture is explicit in the model** — place-of-supply derivation, CGST/SGST vs IGST split, and HSN/SAC codes live in the invoice schema instead of in a spreadsheet bolted on after the first tax notice.
- **Compliance-ready from day 1** — when (hypothetically) the platform onboards its first paying Indian B2C customer, GST is handled correctly without scramble.
- **Auditable invoicing** — every invoice has a sequential number, stored permanently with full content; tax authority audit becomes a database query, not a panic.
- **GSTR-5A monthly summary automated** — finance team gets a ready-to-paste summary, not raw transaction-level data to aggregate manually.

**Harder:**

- **Real implementation work** — invoice generator with 21 fields, place-of-supply rules, GSTIN validation, state collection at signup, GSTR-5A DAG. Several weeks of focused engineering when implementation phase arrives.
- **State-by-state mapping** to maintain (28 states + 8 UTs), with occasional state additions/changes to handle.
- **HSN/SAC code curation**: every billable SKU needs its HSN/SAC; if SKU catalog grows beyond pure SaaS subscription, this needs ongoing curation.
- **Reverse-charge B2B logic** is a separate code path from standard B2C; testing covers both.
- **Manual filing step** remains; the platform produces the summary but human action submits it. Doesn't fully automate.

## Alternatives considered

### Out-of-scope: declare GST/OIDAR outside the deployment's scope

Decision rejected — India *is* on the deployment matrix, so the obligation is live, and the invoice-schema changes it implies are cheap to make now and impossible to apply retroactively to issued invoices. Treating it like 152-ФЗ (where Russia is genuinely not on the deployment matrix) does not apply here.

### Outsource invoicing to a tax-compliance vendor (Avalara, Anrok, Quaderno)

Decision deferred — for actual production operation, a tax-compliance API is the right answer (handles regulation changes, multi-jurisdiction). Owning the IN-specific logic keeps the tax rules inside the invoice model and off a vendor dependency on the billing critical path; a future ADR amendment can adopt a vendor behind the same invoice interface without reshaping the model.

### IGST-only model (skip CGST+SGST distinction entirely)

Partially adopted — for our OIDAR-classified foreign-supplier flow, IGST-only is correct. CGST+SGST split is documented for completeness (and for B2B reverse-charge cases, and for hypothetical future Indian-establishment scenarios) but not exercised in normal flow.

### Aggregate monthly invoice (one invoice per user per month) instead of per-transaction

Decision rejected — Indian GST requires per-transaction invoicing for B2C with sufficient detail; aggregation can be a customer-facing summary but not a substitute for individual invoices.

## See also

- [ADR-0009](0009-pricing-model.md) — pricing model that produces invoiced amounts
- [ADR-0015](0015-payment-provider-abstraction.md) — payment provider integration produces tax-relevant data
- [ADR-0021](0021-compliance-posture.md) — broader compliance framing (amended)
- [ADR-0033](0033-cost-model-methodology.md) — tax cost included in unit economics
- [ADR-0085](0085-airflow-data-pipeline-orchestration.md) — Airflow DAG hosts GSTR-5A monthly automation
- [ADR-0087](0087-multi-region-data-residency.md) — `home_region` drives jurisdiction routing
- [ADR-0093](0093-india-payment-providers.md) — Indian payment providers feed invoice generation
- [ADR-0098](0098-dpdp-act-compliance-posture.md) — DPDP runs alongside GST in the IN compliance matrix
- [ADR-0108](0108-per-region-pricing-policy.md) — pricing constraints inform invoice amounts
