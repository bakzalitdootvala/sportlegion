# 0021. Compliance posture: privacy-by-design scaffolding for the EU + US + IN triad

- **Status:** Accepted
- **Date:** 2026-04-10
- **Deciders:** @bakzalitdootvala
- **Revision history:**
  - 2026-04-10 — Accepted (states a posture, not a technical decision requiring code).
  - 2026-05-06 — Amended (regional scope formalised as **EU + US + IN triad**; DPDP Act 2023 enters scope as the IN-specific privacy regime; CERT-In and DPDP-specific breach reporting added per [ADR-0099](0099-multi-jurisdiction-breach-response.md); GST/OIDAR added as IN-specific tax-regime element per [ADR-0102](0102-gst-oidar-compliance-india.md); SDF design posture per [ADR-0098](0098-dpdp-act-compliance-posture.md); universal 18+ age gate per [ADR-0097](0097-universal-18-plus-age-gate.md) eliminates children's-data complexity across all three jurisdictions).

## Context

SportLegion's service area is the **EU + US + IN triad** . This intersects three major privacy regimes:

- **EU**: General Data Protection Regulation (GDPR) — comprehensive, mature enforcement
- **US**: state-by-state patchwork (CCPA/CPRA in California, plus other states with their own laws), federal sector-specific (HIPAA for health, COPPA for children, FTC for unfair practices), CIRCIA for cyber-incident reporting
- **IN**: Digital Personal Data Protection Act 2023 (DPDP) — substantive enforcement begins May 2027 per [ADR-0098](0098-dpdp-act-compliance-posture.md); CERT-In already operational with 6-hour cyber-incident reporting

Plus a parallel tax-regime concern: India's GST/OIDAR rules require foreign-incorporated SaaS to register and file from the first INR billed to an Indian B2C customer — handled in [ADR-0102](0102-gst-oidar-compliance-india.md).

A commercial deployment would engage legal counsel, nominate a Data Protection Officer, and implement each regime's specific requirements. This deployment has no legal layer and needs none — it processes no real personal data. What it does have is the architecture, and the architecture is where privacy either exists or does not: retention windows, deletion paths, consent records, and log sanitisation are schema and endpoint facts. A policy document cannot add them afterwards.

The question this ADR answers is: **what is the scope of our compliance commitment, and how is it visible in the code?**

## Decision

SportLegion implements **privacy-by-design scaffolding** — a consistent set of technical controls that are the common denominator of modern privacy regimes. The scaffolding is architectural awareness made visible, not a certified compliance programme.

### Scope

- **Universal baseline — specified.** The six principles that GDPR, CCPA/CPRA, and DPDP agree on are expressed in the schema and endpoint contracts. An engineer reading the models, endpoints, and retention policies can verify that privacy considerations shaped the design.
- **Region-specific deepenings — also implemented for the triad.** GDPR-specific structures (DPA notification, lawful basis enumeration, controller/processor distinction at API boundaries), CCPA-specific (Do Not Sell My Personal Information opt-out signal, deletion-on-request), and **DPDP-specific** (per [ADR-0098](0098-dpdp-act-compliance-posture.md): SDF design from day 1, India-based DPO role, Consent Manager integration plan, algorithmic-accountability hooks for the AI assistant) are all designed in. India also gets its tax-regime parallel: GST/OIDAR per [ADR-0102](0102-gst-oidar-compliance-india.md).
- **Out-of-triad region-specific rules — out of scope.** Any region-specific privacy regime outside the active EU + US + IN triad (e.g., LGPD for Brazil, PIPL for China, PDPA for Singapore) is intentionally excluded. Implementing them absent real users in those jurisdictions would be compliance theatre. If the triad ever expands, the ADR is amended accordingly.

### The four-jurisdiction breach-response matrix

Per [ADR-0099](0099-multi-jurisdiction-breach-response.md), an incident may trigger parallel reporting to **CERT-In (IN, 6h)**, **DPDP Board (IN, "without delay")**, **GDPR DPA (EU, 72h)**, and **CISA / state AGs / FTC HBNR (US, varies)** with no single filing satisfying multiple obligations. The incident-response runbook drives all pipelines from one classification step.

### Universal 18+ age gate eliminates children's-data complexity

Per [ADR-0097](0097-universal-18-plus-age-gate.md), the platform is positioned as adults-only globally. This single decision eliminates DPDP children's-data obligations (under 18 with verifiable parental consent), COPPA scope (under 13), and GDPR child-consent complications (13-16 per country) — across all three jurisdictions simultaneously. A clean architectural simplification with a clear product positioning.

### The six universal principles, and how each shows up in code

1. **Consent (explicit, not implied).** `User.consent_at` and `User.marketing_consent_at` are distinct timestamps. The registration endpoint rejects payloads missing the first; marketing-related features refuse to run against a user whose `marketing_consent_at` is null. The future web frontend exposes these as separate checkboxes — not one omnibus "by using this site" blanket.

2. **Purpose limitation.** Every persisted column carries a docstring stating its purpose. The schema has no catch-all `JSONB extra_data` for PII. When someone proposes "let's just add a `notes` column users can fill in", the code review points to this principle — the column either has a concrete use case or it does not ship.

3. **Data subject rights.** Six endpoints, each implementing a concrete right:

   | Right | Endpoint |
   | --- | --- |
   | Access | `GET /v1/me` |
   | Rectification | `PATCH /v1/me` |
   | Portability | `GET /v1/me/export` — JSON dump of everything keyed to the user |
   | Erasure | `DELETE /v1/me` — soft-delete for 30 days, then hard delete via a Celery-beat job |
   | Restriction | `POST /v1/me/restrict` — sets a flag that downstream jobs honour |
   | Objection | `POST /v1/me/object` — topical objection per processing category |

4. **Minimisation and retention.** Every PII-bearing table declares its retention policy in a module-level constant. A Celery-beat job enumerates retention constants and purges rows past their window. `bookings` are retained 3 years (tax considerations), `interactions` 90 days, `audit_logs` 2 years, soft-deleted users 30 days. The policies are surfaced on the frontend privacy page so users can see their own horizon.

5. **Security.** Passwords are `argon2id`. Logs are sanitised (ADR-0012). Object storage uses server-side encryption. TLS is end-to-end, enforced at the Cloudflare edge and re-terminated at the application. Breach-response steps live in `docs/runbooks/` as a procedure, not as an intention. Session UX enforces HTTPS-only cookies, HSTS, and an explicit session-timeout screen.

6. **Accountability.** Every administrative action emits an `audit_logs` row (ADR-0011). Features that introduce or change PII columns are accompanied by a brief Data Protection Impact Assessment in a new ADR — "what PII this adds, what the purpose is, what mitigation is in place, what residual risk we accept". Mermaid data-flow diagrams in DESIGN.md show where PII lives and who has access.

### What this scaffolding does not provide

- **Legal compliance with any specific jurisdiction.** A commercial deployment has to engage counsel, register with regulators, sign DPAs with processors, and implement jurisdiction-specific breach notification. None of that is in the repository — but the *architectural surfaces* for each (DPO role, DPIA template, audit-log infrastructure, breach-response runbook, consent-state audit, algorithmic-accountability hooks, GST invoicing logic) all exist and are exercisable.
- **A real Data Protection Officer.** The DPO role exists in the access-control model and in configuration; a real human filling it would be a commercial-deployment hire.
- **Real DPDP enforcement readiness.** Phase 3 enforcement begins May 2027, so the platform is still inside the design-and-build window; substantive obligations (breach notification, cross-border restrictions, SDF audit) are not yet enforceable. The architecture is ready; the formal exercises (DPIA report, independent audit) wait until enforcement is live.
- **Real PII handling at volume.** The test corpus and the seed data are synthetic. No protocol tests against real subject rights requests, because there are no real subjects.

### Messaging

In external-facing materials (README, project documentation), this ADR is the reference. The phrase is "privacy-by-design scaffolding for the EU + US + IN triad with DPDP-SDF-ready architecture", not "GDPR-compliant" and not "DPDP-compliant" and not "certified anything". Claiming certification we do not have would be misleading; claiming nothing would be underselling the real architectural work.

## Consequences

**Easier:**

- The privacy principles are legible directly in the schema and the endpoints — `deleted_at`, retention jobs, consent timestamps, `DELETE /v1/me` — instead of living only in a policy document that the code may or may not match.
- A future commercial pivot has the surfaces in place. Turning the scaffolding into compliance is an enablement task, not a rewrite.
- New features that touch PII come through the ADR review door, which is the right friction.

**Harder:**

- The scope boundary has to be communicated consistently. A reader who expects "GDPR-compliant" and finds "privacy-by-design scaffolding" should not be surprised — the README and this ADR make the distinction visible.
- Retention jobs and data-subject-rights endpoints are specified as first-class deliverables with their own acceptance tests, not as a later addition. The investment is sized to the architecture, not to today's operational load.
- The "EU + US + IN triad only" scope boundary will come up in conversations about expansion (Brazil, China, SEA). The one-sentence answer — "the active triad is the design surface; out-of-triad regimes are an amendment, not an oversight, and will be added when commercial deployment justifies it".

## Alternatives considered

### Claim GDPR / CCPA / DPDP compliance

Tempting and wrong. Without counsel, without a DPO, without subject-rights protocols tested against a real inbox, the claim is false advertising. Rejected.

### Skip the privacy surface entirely

The other end: no `DELETE /me`, no retention policy, no consent timestamp. Defensible as a focus choice, but each of those surfaces is cross-cutting — retrofitting deletion and retention into a schema that never planned for them means touching every table that holds user data, plus the backups and the warehouse copies. Cheap to design in now, expensive to add later.

### Implement only one jurisdiction (for example, GDPR)

Narrower scope, narrower coverage. GDPR is the most mature regime, and a GDPR-first build would be lawful in the EU while leaving the US and Indian deployments to retrofit their own regimes later. It would also embed GDPR-specific vocabulary ("data controller", "lawful basis", "Article 6") in code that is meant to generalise. The universal six-principle framing costs nothing and generalises better.

### Include out-of-triad regimes (LGPD / PIPL / PDPA / 152-FZ)

Out-of-triad privacy regimes (Brazil's LGPD, China's PIPL, Singapore's PDPA, Russia's 152-FZ, and others) are not in scope for the deployment triad. Implementing their requirements absent real users in those jurisdictions is compliance theatre. Excluding them explicitly is more honest than superficially including. If the triad ever expands (e.g., Brazil added → LGPD added), the ADR is amended accordingly.

## See also

- [ADR-0014](0014-auth-jwt-rotation.md) — RBAC includes DPO role
- [ADR-0034](0034-feature-flags-progressive-delivery.md) — feature flags including `sdf_mode_active`, `dpdp_phase3_enforcement_active`
- [ADR-0073](0073-multi-tenancy-organization.md) — tenant model carries jurisdiction routing
- [ADR-0087](0087-multi-region-data-residency.md) — `home_region` drives applicable jurisdiction
- [ADR-0093](0093-india-payment-providers.md) — RBI-side compliance via Razorpay/Cashfree
- [ADR-0095](0095-trai-dlt-sms-msg91.md) — TRAI DLT compliance for SMS
- [ADR-0097](0097-universal-18-plus-age-gate.md) — 18+ age gate eliminates children's-data complexity
- [ADR-0098](0098-dpdp-act-compliance-posture.md) — DPDP-specific posture (SDF design from day 1)
- [ADR-0099](0099-multi-jurisdiction-breach-response.md) — parallel breach reporting pipelines
- [ADR-0100](0100-pii-redaction-presidio.md) — PII redaction for LLM egress
- [ADR-0102](0102-gst-oidar-compliance-india.md) — GST/OIDAR tax compliance for India
