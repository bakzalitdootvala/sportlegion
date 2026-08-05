# 0099. Multi-jurisdiction breach response — parallel CERT-In, DPDP Board, national-CSIRT, CISA and FTC pipelines

- **Status:** Proposed
- **Date:** 2026-05-07
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-07 — Proposed (design pass for India region; formalises the platform-wide incident response runbook against the four-jurisdiction reporting matrix that emerges with EU + US + IN deployment).

## Context

A cybersecurity or privacy incident on a multi-region SaaS platform triggers reporting obligations to multiple regulators with **different timelines, formats, and content requirements**, often in parallel. Missing a deadline is itself a separate violation in some regimes.

The triad (EU + US + IN) regulatory matrix:

| Jurisdiction | Body | Trigger | Deadline | Format |
|---|---|---|---|---|
| **India** | **CERT-In** | Any "cyber incident" (broad definition: unauthorised access, malicious code, DoS, data theft) | **6 hours** from awareness | Structured form per CERT-In template |
| **India** | **Data Protection Board (under DPDP)** | Personal data breach affecting Indian principals | "Without delay" (interpreted as ASAP, typically <72h) | DPDP-specified format |
| **EU** | **DPA (national)** under GDPR | Personal data breach likely to result in risk | **72 hours** from awareness | National DPA template |
| **EU** | **National CSIRT / competent authority** under NIS2 (Germany: **BSI**, designated as competent authority, SPOC and national CSIRT — CERT-Bund is its division. Italy: **ACN / CSIRT Italia** per D.Lgs. 138/2024. France: **NIS2 is not yet transposed** — the loi Résilience passed only first Senate reading in March 2025, so no NIS2 designation exists to file with yet) | Significant cybersecurity incidents under NIS2, **if the entity is in scope** (Annex I/II sector above the medium-enterprise threshold — but note Art. 2(2)-(4) catch certain entities **regardless of size**; see note below) | **24 hours** early warning; 72h incident notification; final report **1 month after the 72h notification** (not after the incident) — Art. 23(4)(a),(b),(d) | NIS2 incident report to the national authority. **ENISA does not receive entity reports** — cross-border information-sharing to ENISA is the CSIRT's or SPOC's job under Art. 23(6), and the SPOC files a quarterly anonymised summary to ENISA under Art. 23(9); filing with ENISA does not discharge Art. 23 |
| **US** | **CISA** | Critical infrastructure cyber incidents under CIRCIA | **72 hours** for incident; 24h for ransomware payment | CIRCIA reporting form (when finalised) |
| **US** | **State AGs** (CCPA/CPRA + state breach laws) | Personal data breach affecting state residents | **State-by-state** — varies (CA, NY, IL, TX often shortest) | State-specific notice templates |
| **US** | **FTC** under the **Health Breach Notification Rule** (16 CFR Part 318) | Breach of identifiable health records held by a vendor of personal health records — which is exactly what wearable-derived data (Strava / Garmin / WHOOP / Polar) makes us. **HIPAA does not apply**: it binds covered entities — health plans, clearinghouses, and providers that **transmit health information in electronic form in connection with a covered transaction** (45 CFR §160.103) — and their business associates; a consumer fitness platform is neither | Individuals: without unreasonable delay, **≤60 calendar days**. FTC: **contemporaneously with individual notice** where ≥500 individuals are affected; annually within 60 days of year-end below that threshold | FTC HBNR notice + FTC online form |
| **All** | **Affected users** | Personal data breach with risk | Varies. DPDP: without delay. GDPR: without undue delay where high risk (Art. 34). **California: within 30 calendar days of discovery or notification** (Civ. Code §1798.82 as amended by SB 446, Ch. 319 Stats. 2025, effective 2026-01-01) — note this is the state breach statute, **not** CCPA/CPRA, which sets no notification clock at all | User-facing notification |
| **US (CA)** | **California Attorney General** | Breach affecting **>500 California residents** (this threshold is long-standing under §1798.82(f)) | **≤15 calendar days** after notifying residents — the deadline itself is what SB 446 added, effective 2026-01-01 | CA AG online submission |

A platform-level cyber incident affecting users across all three regions can require **5+ regulator filings within 6 hours** plus user notifications. Without a structured runbook, this is unmanageable; mistakes during incident response compound the underlying breach into a compliance violation.

## Decision

**The platform's incident response runbook (`docs/runbooks/incident-response.md`) drives parallel reporting pipelines for all applicable jurisdictions, triggered automatically based on classified incident scope. The runbook is the single coordination document; each regulator gets its own filing track but all start from the same incident-classification step.**

### Incident classification step

The first action on any suspected incident:

1. **Confirm the incident is real** (not a false-positive monitoring alert) — bias toward over-reporting if uncertain
2. **Classify scope**:
   - **Cyber-only** (no personal data confirmed exposed): CERT-In track only (if Indian users involved or platform infrastructure in IN); CISA track if US critical-infrastructure-relevant; no privacy-regulator filings yet
   - **Personal data breach** confirmed or likely: privacy-regulator tracks activate per affected jurisdictions
   - **Health-data breach** (wearable data exposed): FTC HBNR pipeline added if US users affected; DPDP breach duty in India (DPDP has no separate "heightened" category — the taxonomy was dropped from the 2023 Act)
   - **Children's-data breach**: not applicable per [ADR-0097](0097-universal-18-plus-age-gate.md) (no minor data on platform)
3. **Determine affected jurisdictions** by querying breach scope: which tenants, which user cohorts (by `User.home_region` per [ADR-0087](0087-multi-region-data-residency.md))
4. **Start the timer** — `incident_aware_at` is the canonical clock all deadlines compute from; documented in incident channel as the first message

### Parallel filing pipelines

Each pipeline is a checklist with role assignment:

#### CERT-In pipeline (Indian incidents) — 6h deadline

- **Hour 0–1**: incident awareness; CERT-In-bound checklist activated
- **Hour 1–4**: scope determination and evidence collection (logs, indicators of compromise, affected systems)
- **Hour 4–5**: CERT-In form preparation; review by DPO
- **Hour 5–6**: form submitted via CERT-In incident-reporting portal; submission acknowledgement persisted to incident record

CERT-In form template stub maintained at `ops/runbooks/cert-in-form-template.md`.

#### DPDP Board pipeline (personal data breach affecting Indian principals)

- **Within 72h target** (DPDP "without delay" interpreted as ≤72h based on industry consensus pre-Phase-3 enforcement)
- Notification to affected principals within the same window via in-app + email
- Notification to Data Protection Board via dedicated portal (operational once Phase 3 enforcement starts; pre-Phase 3, file via Board's general-correspondence channel as good-faith disclosure)
- DPO reviews and signs off

#### GDPR DPA pipeline (personal data breach affecting EU principals) — 72h deadline

- Standard DPA notification to lead supervisory authority (determined by main establishment under GDPR Article 56)
- For platform with no EU establishment: file with each affected member-state's DPA
- DPA template per `docs/compliance/gdpr-breach-notice-template.md`

#### NIS2 pipeline — national CSIRT, 24h early warning / 72h notification / 1 month final report

**Applicability is not assumed.** NIS2 binds entities in the Annex I / Annex II sectors above the medium-enterprise threshold — with the caveat that Art. 2(2)-(4) reach some entities irrespective of size (public electronic-communications providers, trust service providers, TLD/DNS, sole provider in a member state, entities critical under Dir. 2022/2557, central government administration); none of those describe us. A sport-facility booking SaaS is not obviously in either annex; the trigger to re-assess is a tenant that is itself an in-scope entity, or a national transposition that sweeps us in. Until that assessment lands, this pipeline is **prepared but not asserted as an obligation**.

- Early-warning notification within 24h to the **national CSIRT** of the affected member state — CERT-FR/ANSSI (France), BSI (Germany), ACN (Italy). Not to ENISA: under Art. 23 the report goes to the CSIRT or competent authority, and ENISA's role is cross-border aggregation, not receipt.
- Incident notification within 72h
- Final report within 1 month

The platform's classification under NIS2 (essential vs important vs out-of-scope) is documented in `docs/compliance/nis2-classification.md` (deferred deliverable, scaffolded).

#### CISA / CIRCIA pipeline (US, 72h for cyber incident; 24h for ransomware payment)

- Final CIRCIA reporting requirements being implemented in 2026; format template tracked at `ops/runbooks/circia-form-template.md`
- Filed via CISA's reporting portal

#### State AG pipeline (US, varies by state)

- Triggered for each US state with affected residents
- Templates per state in `ops/runbooks/state-ag-templates/{state}.md` (most-active states: CA, NY, IL, TX, MA pre-built; others added as needed)
- File via state AG portals or paper-filing per state requirements

#### FTC Health Breach Notification pipeline (US, wearable-derived health data)

**Why this rule and not HIPAA.** HIPAA binds *covered entities* — health plans, clearinghouses, and providers that **transmit health information in electronic form** in connection with a covered transaction — and their business associates (45 CFR §160.103). A consumer fitness and booking platform is neither, and "the data feels medical" is not a HIPAA predicate; the covered-entity relationship is. The rule that **does** bind us is the **FTC Health Breach Notification Rule (16 CFR Part 318)**, written precisely for vendors of personal health records outside HIPAA, and amended effective 29 July 2024 to reach health apps and fitness trackers that draw data from multiple sources — which is exactly the Strava / Garmin / WHOOP / Polar integration in [ADR-0064](0064-wearables-integration.md).

- Wearable-derived data (heart rate, recovery, sleep, training load) is treated as identifiable health information.
- **Individuals**: notice without unreasonable delay and in no case later than **60 calendar days** after discovery.
- **FTC**: for breaches involving **500 or more individuals**, notice to the FTC is provided **contemporaneously with the individual notice** — i.e. without unreasonable delay and no later than 60 calendar days after discovery. For breaches involving **fewer than 500**, notice may be logged and submitted **annually, no later than 60 calendar days after the end of the calendar year**. (The pre-2024 rule's ten-business-day FTC deadline was **repealed** by the amendments effective 29 July 2024 — do not implement it.)
- Media notice required where ≥500 residents of a single state or jurisdiction are affected.
- File via the FTC's online HBNR notification form.
- HIPAA re-enters scope only if the platform ever signs a Business Associate Agreement with a covered entity (e.g. an insurer-sponsored corporate wellness programme). That is the documented trigger to add an HHS OCR pipeline; today there is none.

#### Affected-user notification pipeline

- In-app notification + email + (where critical) WhatsApp/SMS via [ADR-0094](0094-whatsapp-business-api-bsp.md), [ADR-0095](0095-trai-dlt-sms-msg91.md)
- Template per breach class (privacy / cyber / availability) in `ops/runbooks/user-notification-templates/`
- Per [DPDP](0098-dpdp-act-compliance-posture.md): Indian users notified through Consent Manager once Phase 2 active; via direct notification pre-Phase 2 and as fallback always

### Coordination during incident

- **Single Incident Channel** (Slack + voice bridge): all responders, all jurisdictions, single time-of-day clock
- **Incident Commander** role (rotating; formal ICS-style): owns timeline, assigns subtasks
- **DPO** role on every personal-data-breach incident: signs off on user-facing notifications and regulator filings
- **Communications lead**: handles public statement (if any), press inquiries, customer support escalation
- **Engineering lead**: technical containment, evidence preservation
- **Legal counsel** (external retainer or DPO-equivalent): regulator-language review

Time-of-day-aware on-call: incidents declared at 03:00 IST → primary IC is whichever timezone has on-call coverage; handoff at shift change with full timeline replay.

### Evidence preservation

Forensic-grade evidence pipeline:

- **All log streams** (audit, access, application, infrastructure) frozen at incident-aware-at timestamp; copies preserved to immutable WORM store
- **Vault audit log** preserved (per [ADR-0077](0077-secrets-management-vault.md)) — Vault decisions during incident window
- **Database snapshots** taken at incident-aware-at on all affected services
- **Network traffic captures** retained 30 days (operational baseline; extended on incident)
- **Retention** for evidence: 7 years (longer than any individual regulator's statute of limitations)

### Communications discipline

- **No premature disclosure** — until classification is confirmed and scope determined, no external statement
- **No speculation** in regulator filings — facts only; "investigation ongoing" is acceptable; guesses about cause/impact are not
- **Coordinated timing** across regulator filings — file all 6h-deadline regulators together; file 72h-deadline regulators together; minimise scoop risk

### Tabletop exercises

Quarterly tabletop exercises rehearse the multi-jurisdiction filing flow:

- Q1: cyber-only incident (CERT-In + CISA tracks)
- Q2: personal data breach affecting all three regions (full matrix)
- Q3: ransomware (CIRCIA 24h ransomware-payment-disclosure scenario)
- Q4: health-data breach (FTC HBNR + DPDP breach notification)

Output of each tabletop: gaps in runbook → `docs/runbooks/incident-response.md` updates, tracked in commit log.

### Active and historical incidents

`docs/incidents/` directory holds postmortems for any actual incident, regardless of severity. Each postmortem includes:

- Timeline (incident-aware-at → containment → resolution → public-disclosure)
- Filings made (which regulators, which deadlines, which forms)
- Root cause
- Customer impact (affected users by region, duration)
- Remediation actions
- Lessons learned

A sample postmortem (`docs/incidents/sample-postmortem.md`) is provided in the repository as a working template; no incidents have occurred to date.

## Consequences

**Easier:**

- **Coordinated multi-jurisdiction response** — no scrambling to figure out who needs what; the runbook drives.
- **Defensible regulatory posture** — evidence of process discipline (tabletop exercises, evidence preservation, structured filings) materially reduces post-incident penalty exposure.
- **Cross-jurisdictional consistency** — affected users in IN, EU, US receive coordinated notifications, not staggered or inconsistent ones.
- **Operational drillability** — runbook is a real artefact that can be tested via tabletop; not just a paper plan.

**Harder:**

- **Significant operational machinery** — incident channel infrastructure, role assignments, on-call rotation, evidence-pipeline tooling all require build and maintenance.
- **Quarterly tabletop exercises consume time** — half-day per exercise × 4 per year × cross-functional team. Real cost.
- **Maintaining current regulatory templates** — CERT-In, DPDP Board, national-CSIRT NIS2, CISA CIRCIA, FTC HBNR, state AG forms all evolve; templates need refresh on regulation changes.
- **Triple-region on-call coverage** required — incident declared at any hour in any region must reach a qualified IC quickly.

## Alternatives considered

### Single-pipeline (file with whichever regulator the incident "primarily" affects)

Decision rejected — many incidents will affect multiple jurisdictions; failing to file with all applicable regulators is itself a violation. Parallel pipelines are the only correct model.

### Outsource incident response to a third-party SOC / IR firm

Decision rejected at this stage — a real production deployment would absolutely engage an IR retainer (CrowdStrike, Mandiant, etc.) for forensic investigation. The runbook still has to exist on our side; the IR firm executes within our process. Architecture decision is the same either way.

### File only with the most-stringent regulator (CERT-In's 6h) and assume that satisfies others

Decision rejected — different regulators want different content (CERT-In's cyber-incident form ≠ GDPR's data-breach notification ≠ the FTC HBNR's breach notice). One filing does not satisfy multiple obligations.

### Wait until classification is fully confirmed before any filing

Decision rejected — under CERT-In's 6h clock, "fully confirmed" often comes after the deadline. The framework here is "file what you know, supplement as you learn", consistent with regulator expectations.

## See also

- [ADR-0014](0014-auth-jwt-rotation.md) — auth audit trail relevant to incident evidence
- [ADR-0021](0021-compliance-posture.md) — broader compliance framing (amended in this sweep for triad)
- [ADR-0029](0029-ai-security-posture.md) — AI-specific incident classification
- [ADR-0037](0037-dependency-security-and-sbom.md) — supply-chain incident category
- [ADR-0038](0038-secrets-rotation-policy.md) — secret-compromise incident response
- [ADR-0077](0077-secrets-management-vault.md) — Vault audit log preservation
- [ADR-0087](0087-multi-region-data-residency.md) — residency-aware affected-jurisdiction determination
- [ADR-0094](0094-whatsapp-business-api-bsp.md) — WhatsApp as user-notification channel
- [ADR-0095](0095-trai-dlt-sms-msg91.md) — SMS as user-notification channel
- [ADR-0097](0097-universal-18-plus-age-gate.md) — children's-data scope (eliminated)
- [ADR-0098](0098-dpdp-act-compliance-posture.md) — DPDP scope detail
