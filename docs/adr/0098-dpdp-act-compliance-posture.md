# 0098. DPDP Act compliance posture — design as Significant Data Fiduciary from day 1

- **Status:** Proposed
- **Date:** 2026-05-06
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-06 — Proposed (design pass for India region; concretises India's data-protection posture as the third-region addition shifts the compliance matrix; complements the broader [ADR-0021](0021-compliance-posture.md) amendment that establishes the EU + US + IN triad).

## Context

India's Digital Personal Data Protection Act 2023 (DPDP) is the third major privacy regime the platform operates under (alongside GDPR for EU and CCPA/CPRA for US). DPDP's substantive provisions enter enforcement in three phases:

- **Phase 1 (since 14 November 2025)**: Definitions, Board constitution, procedural rules. No substantive Data Fiduciary obligations enforceable.
- **Phase 2 (14 November 2026)**: Consent Manager framework operational.
- **Phase 3 (13 May 2027)**: Substantive obligations live — notice-and-consent, security safeguards, breach notification, children's data (handled in [ADR-0097](0097-universal-18-plus-age-gate.md) by the universal 18+ gate), Significant Data Fiduciary (SDF) obligations, cross-border transfer restrictions, data-principal rights.

The platform is inside the **transition window** until Phase 3 enforcement begins. The compliance strategy has two axes:

1. **Should the platform expect to be classified as a Significant Data Fiduciary (SDF)?** If yes, the additional obligations (India-based DPO, annual DPIA, annual independent audit, algorithmic-accountability disclosures, possible localisation directives) shape the architecture. If no, baseline DPDP applies.

2. **What's the cross-border transfer posture?** DPDP's Section 16 uses a **negative-list model**: by default, transfer is permitted; the government may publish a list of restricted jurisdictions. No such list has been notified to date, and EU/US destinations are politically improbable to be blacklisted.

The platform's profile against SDF criteria (Section 10 + Rule 13):

- **Volume of personal data processed** — multi-tenant SaaS scaling toward operator chains with 1000s of users each; reaching the implicit ~5M IN principals threshold (industry expectation, not officially notified) is plausible at scale
- **Sensitivity** — health-adjacent (wearable data: Strava/Garmin/WHOOP/Polar heart rate, recovery, training load), behavioural (booking patterns, attendance), conversational (AI assistant transcripts)
- **Risk to sovereignty / electoral integrity** — not applicable (apolitical product)
- **Use of "emerging tech"** — yes (LLM-based AI assistant, behavioural recommendations, vector search)

**Two of four factors hit firmly: sensitivity + emerging-tech.** Realistic forecast: **the platform should expect SDF classification under any reasonable Board interpretation.**

## Decision

**The platform is designed as a Significant Data Fiduciary (SDF) under DPDP from day 1.** SDF-only obligations are designed and documented now; activation flag controls whether obligations are *exercised* (formally produced as DPIA reports, audit deliverables, etc.) or kept as design-state-only until classification is confirmed.

The cross-border posture follows DPDP's negative-list model: **EU + US destinations remain permitted and used** for cross-region replication and disaster recovery; if a future blacklist notification names a destination, contingency plans (data segmentation by region) execute as outlined in [ADR-0087](0087-multi-region-data-residency.md).

### What "designed as SDF from day 1" means concretely

The following SDF-specific machinery is built into the architecture:

#### 1. Data Protection Officer (DPO) role

A DPO role is provisioned in the access-control model from day 1 (per [ADR-0014](0014-auth-jwt-rotation.md) RBAC). When SDF classification is confirmed, the DPO seat is filled by a person physically based in India per DPDP requirement. The DPO has read-access to all PII data processed by the platform for audit purposes, write-access to consent-management dashboards, and notification rights to the Data Protection Board.

DPO contact details published in the platform's privacy notice (per Phase 3 obligation).

#### 2. Annual Data Protection Impact Assessment (DPIA)

DPIA template lives in `docs/compliance/dpia-template.md`. Annual DPIA covers:

- Categories of personal data processed (PII, health-adjacent, behavioural, conversational)
- Purposes of processing per category
- Data flows: collection points, storage locations, processing locations, sharing, retention
- Risks per category and mitigation measures
- Tenant-categorisation (which tenants opt into which AI features)
- Cross-border transfers and the legal basis for each

The DPIA is run as an Airflow DAG aggregating evidence from running services + manual sections. Output stored to object storage; circulated to DPO and (when SDF confirmed) to Board on request.

#### 3. Independent third-party audit (annual)

Audit hooks built into observability layer:

- **Data-access audit log** (separate from operational logs): every read of a user's PII includes `(actor_service, actor_user, target_user, fields_accessed, timestamp, purpose)` to a tamper-evident WORM store
- **Consent-state audit**: every consent grant, withdrawal, scope change recorded immutably
- **AI inference audit**: every LLM call against user data records `(user_id, prompt_categories, model_used, redaction_applied)` for algorithmic-accountability review

The audit deliverable is exportable on demand for a contracted independent auditor.

#### 4. Algorithmic accountability for AI assistant

The AI pipeline (per [ADR-0016](0016-rag-as-langgraph-stategraph.md), [ADR-0028](0028-multi-agent-role-decomposition.md)) carries explainability hooks:

- Every recommendation surfaces *why* — which user history, which corpus chunks, which programme rules contributed
- Every behavioural-pattern-derived suggestion records the underlying signal (booking history N=X, wearable trend Y) at the time of recommendation generation
- Recommendations against minors are not produced because minors are not on the platform per [ADR-0097](0097-universal-18-plus-age-gate.md)
- Adverse-effect category (e.g. recommending high-intensity training to a user showing recovery deficit) flagged for human review per [ADR-0069](0069-human-in-the-loop-interrupt-pattern.md)

The "what factors drove this AI output" trace is queryable via internal API for DPO and audit.

#### 5. Consent Manager integration (deferred)

The Consent Manager framework becomes operational 14 November 2026. Until then, consent is collected and managed in-platform via the standard Privacy Notice + opt-in flow.

When Consent Managers register and become operational, the platform integrates with at least one registered Consent Manager (RBI-style, India-incorporated entity) to allow Indian users to manage consent through a Consent Manager of their choice. Integration tracked in roadmap as deferred work.

#### 6. Cross-border transfer documentation

Each data flow that crosses the Indian border has a documented legal basis in `docs/compliance/cross-border-transfers.md`. Today, the basis is "permitted under DPDP Section 16 default + sectoral compliance with applicable destination laws (GDPR for EU, CCPA for US)". If/when negative list notifies, this document is updated and corresponding flows re-routed.

#### 7. Data subject rights

The standard Phase 3 data-principal rights surface as a self-serve panel in the user account:

- **Right to access**: download all personal data processed about the user as a JSON archive
- **Right to correction**: edit profile data; for derived data (recommendations, conversation summaries), request regeneration
- **Right to erasure**: delete account; soft-delete + 30-day grace + hard-delete + cascade to AI conversation history per [ADR-0074](0074-soft-delete-pattern.md)
- **Right to grievance**: in-app form routes to DPO via dedicated `dpo@<tenant-domain>` mailbox

Erasure is exercised through the same RLS-aware soft-delete pipeline as the rest of the system; right-to-erasure is *not* a separate code path from the existing soft-delete machinery, just a different trigger.

### What's *not* required for SDF (clarifying)

- **Hard data localisation** — DPDP does not require it for general SaaS; only sectoral (RBI payment data) carve-outs apply. No general "all IN data must stay in IN".
- **Government data-sharing on demand for everything** — only specific categories under Section 36 (national security, etc.). General SDF status does not trigger ad-hoc government access.
- **Open-source disclosure of model architecture** — algorithmic accountability is about explainability and audit-trail, not source-code-publication.

### Penalty exposure modelling

Under Phase 3:

- ₹250 cr (~$30M) — failure of reasonable security safeguards leading to a breach
- ₹200 cr — breach notification failure or children's data violation (children's-data carve-out: not applicable per [ADR-0097](0097-universal-18-plus-age-gate.md))
- ₹150 cr — SDF additional obligation failure
- ₹50 cr — residual contraventions

Penalties are per-contravention, not aggregated. Risk modelling in `docs/compliance/dpdp-risk-register.md` (deferred deliverable, scaffolded now).

### Activation timeline

- **Until Nov 2026**: SDF design lives in code/docs but is not formally exercised; consent collection runs through in-platform UX
- **Nov 2026 (Phase 2)**: Consent Manager integration becomes available; pilot with one registered Consent Manager
- **May 2027 (Phase 3)**: Substantive enforcement; if SDF classified, formally produce DPIA, engage independent auditor, publish DPO contact, integrate with Consent Manager fully

### What's *not* in this ADR (covered elsewhere)

- Children's data — see [ADR-0097](0097-universal-18-plus-age-gate.md) (universal 18+ gate eliminates the surface)
- Breach notification mechanics — see [ADR-0099](0099-multi-jurisdiction-breach-response.md) (CERT-In + DPDP Board parallel pipelines)
- PII redaction for LLM egress — see [ADR-0100](0100-pii-redaction-presidio.md)
- Cross-border transfer infrastructure — see [ADR-0087](0087-multi-region-data-residency.md) (residency framework) and [ADR-0021](0021-compliance-posture.md) (broader compliance framing)

## Consequences

**Easier:**

- **Phase 3 readiness** baked into the architecture before enforcement starts. No scramble in May 2027.
- **Audit-ready posture** from day 1 — auditor can be engaged on short notice once SDF classification is confirmed.
- **Algorithmic-accountability hooks** double as observability, debuggability, and explainability features useful beyond compliance.
- **Cross-border posture is honest** — documents the legal basis explicitly rather than handwaving.

**Harder:**

- **Build cost up front**: DPIA template, audit-log infrastructure, consent-state audit, algorithmic-accountability traces — all real engineering work paid before regulatory necessity.
- **Operational discipline required ongoing**: even pre-classification, the audit-log pipeline must be maintained and validated; otherwise the post-classification audit fails.
- **DPO role is real organisational commitment** when classified — needs an India-resident person with privacy-law fluency.
- **AI explainability constraints** — the recommendation pipeline must explain itself; this constrains some kinds of opaque-but-useful ML approaches that could otherwise be considered.

## Alternatives considered

### Wait for SDF classification before designing for SDF

Decision rejected — by the time classification is confirmed (post-Phase 3), retrofitting the architecture (audit logs, algorithmic accountability, DPIA template, consent-state audit) is significantly more expensive than building it correctly from day 1. Compliance debt is worse than technical debt.

### Design for non-SDF baseline only; deal with SDF if/when it happens

Decision rejected — the multi-factor test pretty clearly hits the platform's profile (sensitivity + emerging tech). Betting on non-classification is a poor risk posture.

### Forgo the Indian market entirely to avoid DPDP scope

Decision rejected — that contradicts the entire reason India was added as the third region. Compliance cost is the price of access to one of the world's largest mobile-first markets.

### Outsource the entire compliance posture to a third party (compliance-as-a-service vendor)

Decision rejected — a vendor can run the operational programme (notice templates, consent-record keeping, audit calendar), but SDF-readiness is a property of the data model: consent state, retention windows, deletion propagation, and cross-border routing live in our schema and our request path. No external platform can supply those, and buying one before they exist would hide their absence rather than fix it. In a real production deployment of similar shape, a compliance vendor (OneTrust, TrustArc, Securiti) would absolutely be in the picture for the operational delivery; the platform's *internal* posture as SDF-ready remains the right architecture either way.

## See also

- [ADR-0014](0014-auth-jwt-rotation.md) — RBAC that includes DPO role
- [ADR-0016](0016-rag-as-langgraph-stategraph.md) — AI pipeline that needs explainability hooks
- [ADR-0021](0021-compliance-posture.md) — broader compliance framing (amended in this sweep for triad)
- [ADR-0028](0028-multi-agent-role-decomposition.md) — multi-agent AI for explainability per role
- [ADR-0034](0034-feature-flags-progressive-delivery.md) — feature flags including `sdf_mode_active`
- [ADR-0069](0069-human-in-the-loop-interrupt-pattern.md) — adverse-effect AI output review
- [ADR-0074](0074-soft-delete-pattern.md) — soft-delete pipeline used for right-to-erasure
- [ADR-0087](0087-multi-region-data-residency.md) — residency framework for cross-border transfers
- [ADR-0097](0097-universal-18-plus-age-gate.md) — children's-data surface eliminated by 18+ gate
- [ADR-0099](0099-multi-jurisdiction-breach-response.md) — breach notification pipelines
- [ADR-0100](0100-pii-redaction-presidio.md) — PII redaction for LLM egress
