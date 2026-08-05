# 0097. Universal 18+ age gate — adults-only service positioning

- **Status:** Proposed
- **Date:** 2026-05-05
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-05 — Proposed (design pass for India region; resolves DPDP children's-data complexity by making the policy globally uniform).

## Context

The introduction of India to the platform's regional matrix surfaces an unusually strict children's-data regime under the Digital Personal Data Protection Act 2023 (DPDP):

- **Child = under 18 years of age** (broader than COPPA's under-13 in the US, broader than GDPR's 13–16 range in the EU)
- **Verifiable parental consent required** before any processing of a minor's personal data (technical verification: government ID, DigiLocker, OTP-against-verified-parent record — explicitly *not* a self-declaration checkbox)
- **Behavioural monitoring is banned** for minors — even with parental consent
- **Targeted advertising is banned** for minors — even with parental consent
- Penalty: up to ₹200 crore (~$24M) per contravention

For a fitness/wellness platform with AI-assisted recommendations, wearable health-data integration, and behavioural-pattern-driven booking suggestions, full compliance with under-18 processing requirements would require:

- Hard age verification at signup (DigiLocker / government ID flow)
- Parental consent collection workflow (out-of-band: SMS OTP to parent, parent identification, parent signature)
- Service-level differentiation: AI features, recommendations, wearable integration disabled for minors even with consent
- Storage of consent receipts and parent-identity proofs
- Audit trail for every minor-data interaction

This is achievable but represents significant feature complexity *and* significant compliance/legal risk. A single misstep (e.g. a marketing email sent to a 17-year-old user without parental consent) is a six-figure penalty event.

The alternative is to position the service as **adults-only** globally and refuse minor signups outright. This eliminates DPDP children's-data risk, COPPA risk in the US, and GDPR child-consent risk in the EU in a single architectural decision. It also matches the realistic user demographic: adult fitness/gym/wellness booking is overwhelmingly an 18+ market segment.

## Decision

**The platform is positioned as an adults-only service. Users under 18 are not permitted to register on the platform — globally, regardless of jurisdiction.** The decision applies uniformly across all regions (EU, US, IN) to keep the policy and the implementation simple.

### Implementation

Hard age gate at registration:

- **Date of Birth (DOB) collected at signup** as a mandatory field
- **Server-side validation**: `age = (now - dob).years; reject if age < 18`
- **Reject error message**: clear, professional, non-stigmatising — "SportLegion is an adults-only platform. We require all users to be 18 years of age or older. We're sorry we can't serve you at this time."
- **No "lie about your age" workaround supported**. Self-attestation that turns out to be false is grounds for account suspension; if discovered post-signup, the account is closed and any minor-data is deleted under DPDP/GDPR right-to-erasure paths

### Tenant-operator-side implications

Operators (gym chains, sport facilities) are responsible for enforcing physical-access age policies at their facility level. The platform does not police whether a 16-year-old enters a gym (that is the operator's facility staff responsibility). The platform's responsibility is the *digital* surface — booking, account, AI, notifications, recommendations.

This is reflected in the tenant onboarding terms: operators acknowledge that the SportLegion platform is for adult-bookable services only. Operators serving minors (junior sport academies, school programs) cannot use the platform for the minor cohort and must use facility-staff-managed booking flows for that cohort. We make this explicit in tenant TOS and operator onboarding documentation.

### Marketing positioning

The "adults only" stance is presented positively, not defensively:

- **Core slogan supplement**: "Find your sport, anywhere — adult fitness and sport for grown-ups."
- **Brand voice in marketing copy**: oriented to professional adults balancing fitness with work, rather than youth-coaching context
- **Pricing tiers**: framed for adult disposable-income brackets, not family or junior pricing
- **AI assistant tone**: peer-to-peer adult-to-adult guidance, not coach-to-trainee instructional tone

This avoids "parental oversight" UX entirely and aligns naturally with the Cult.fit / Mindbody / Glofox reference UX patterns per [ADR-0107](0107-marketing-service-bounded-context.md), which target adult fitness markets.

### Edge cases and policy

- **18th birthday**: a user can register on or after their 18th birthday; the platform accepts the signup as of midnight in their declared timezone
- **Account inheritance**: if an existing adult user passes away, account closure follows standard procedure; no inheritance-of-account flow
- **DOB modification post-signup**: not permitted via self-serve. Manual support process for legitimate corrections (typo in initial entry); audit-logged
- **DOB privacy**: DOB is PII; stored encrypted at rest per Vault Transit per [ADR-0077](0077-secrets-management-vault.md); used only for age verification at signup and for age-class analytics in warehouse (anonymised post-aggregation)

### What's preserved by this decision

- **No verifiable parental consent flow needed** — eliminates DigiLocker integration, OTP-to-parent flow, parent-identity verification
- **No minor-class behaviour-monitoring carve-outs in AI assistant** — the AI features apply uniformly to all users
- **No minor-class wearable-data restrictions** — Strava/Garmin/WHOOP/Polar integration applies to all users
- **No minor-class targeted-marketing exclusion logic** — `sportlegion_marketing` per [ADR-0107](0107-marketing-service-bounded-context.md) operates without minor-class branching
- **No minor-class data-retention differential** — standard retention applies uniformly
- **No COPPA scope** in the US — the service is not directed to children under 13 because it is not directed to anyone under 18
- **No GDPR child-consent special handling** in the EU — the service does not process children's data
- **No DPDP children-data obligations** in India — the service does not process minors' data

### What this does *not* eliminate

- **Adult DPDP / GDPR / CCPA obligations** remain in full force
- **All other DPDP requirements** (consent, breach notification, data principal rights, SDF posture) apply unchanged — see [ADR-0098](0098-dpdp-act-compliance-posture.md)
- **Verification rigour**: self-declared DOB is a fraud surface. We accept this risk because the alternative (verified-DOB via government ID for every signup) destroys conversion rates and adds significant friction

### Storage and audit

DOB stored in `sportlegion_booking_db.users.date_of_birth`, encrypted at rest. Age-derived fields computed on read; never stored as a denormalised "current age" column.

Audit log entry on every signup: `signup.age_verified.v1` event including the verified age (not the DOB). DOB itself never appears in events or logs (PII minimisation per [ADR-0012](0012-log-payload-sanitisation.md)).

## Consequences

**Easier:**

- **Massive simplification** of the children's-data surface across three jurisdictions. A combinatorially-complex parental-consent flow is replaced by a single age-comparison check.
- **Reduced compliance risk** — six-figure penalty exposures from accidental processing of minor data are eliminated by not having any minor data.
- **Cleaner product positioning** — adults-only is a coherent brand stance, not a hedge or a disclaimer.
- **Faster signup flow** — one extra field (DOB), one validation, no verification dance.
- **AI assistant freed** — no minor-context behavioural restrictions to enforce in the recommendation pipeline.

**Harder:**

- **Lost addressable market** — 16- and 17-year-olds who would use a fitness booking platform now cannot. For the urban-adult fitness/gym demographic this is small (under-18 represent a thin slice of self-paying drop-in gym/yoga/sport facility customers); for junior sport academies it is significant. Operators serving minors via the platform's *digital* surface need an alternate booking mechanism.
- **Self-declared age has fraud risk** — minors lying about age and signing up. We catch this only if behavioural patterns or content reveal the discrepancy; otherwise we are technically processing minor data unknowingly. Mitigation: terms-of-service rescission clause, account closure on discovery, prompt deletion under right-to-erasure.
- **Tenant operator confusion** — operators serving minors must understand the platform doesn't cover that segment digitally; tenant onboarding documentation makes this explicit.

## Alternatives considered

### Full DPDP / COPPA / GDPR-child compliance flow (verifiable parental consent)

Decision rejected — extreme implementation complexity (DigiLocker integration, OTP-to-parent flow, parent-identity verification, behaviour-monitoring carve-outs, audit trails for minor-data interactions), high ongoing compliance/legal risk, and questionable business value given the small demographic at stake. The cost-benefit does not justify the build.

### Geo-fenced policy (adults-only in IN, allow minors with consent in EU/US)

Decision rejected — operationally complex to maintain three different policies, easy to make an enforcement mistake at the boundary, brand-confusing ("are we adults-only or aren't we?"). Universal policy is simpler and safer.

### Self-declaration TOS only (no DOB collection, "by signing up you confirm 18+")

Decision rejected — too weak under DPDP. While checkbox-affirmation is technically not a violation if the user lied, the absence of any age signal makes the platform's posture indefensible if a regulator audits or a minor-data incident emerges. DOB collection establishes the rejection-at-source posture.

### Soft soft-block (allow under-18 with restricted feature set)

Decision rejected — under DPDP this is not allowed without verifiable parental consent. A "minor with restricted features" mode would require all the same children's-data infrastructure, defeating the simplification purpose.

### Hybrid (DOB collection optional + TOS hard checkbox)

Decision rejected — partial measure with all the costs of DOB collection but none of the protective rejection logic. Picks neither benefit cleanly.

## See also

- [ADR-0012](0012-log-payload-sanitisation.md) — DOB never appears in logs (PII minimisation)
- [ADR-0021](0021-compliance-posture.md) — overall compliance framing (amended in this sweep for triad)
- [ADR-0073](0073-multi-tenancy-organization.md) — operator-tenant onboarding TOS context
- [ADR-0077](0077-secrets-management-vault.md) — Vault Transit for DOB encryption at rest
- [ADR-0098](0098-dpdp-act-compliance-posture.md) — DPDP adult-data obligations remain
- [ADR-0099](0099-multi-jurisdiction-breach-response.md) — incident response (no children's-data class needed)
- [ADR-0107](0107-marketing-service-bounded-context.md) — marketing voice / positioning aligned with adults-only
