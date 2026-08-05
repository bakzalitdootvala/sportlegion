# 0087. Multi-region data residency for GDPR and global privacy compliance

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0021](0021-compliance-posture.md) established SportLegion's compliance stance as "privacy-by-design scaffolding, not certified compliance," scoped to the **EU + US + IN triad**. With the multi-tenant SaaS positioning from [ADR-0073](0073-multi-tenancy-organization.md) and the geographic spread of the launch tenant (France, Germany, Italy, USA, India), the **data-residency surface** has expanded:

- **EU users (Paris, Berlin, Rome)** — GDPR Article 44+ governs cross-border transfer of personal data. EU users' personal data must either remain in the EU or be transferred under adequacy decisions, Standard Contractual Clauses (SCCs), or other lawful mechanisms. Three EU member states share one regulatory framework but three supervisory authorities (CNIL / BfDI / Garante Privacy).
- **US users (Los Angeles)** — CCPA/CPRA governs sale of personal information and grants right-to-know / right-to-delete. No strict data-residency requirement *per se*, but cross-border treatment matters.
- **Indian users (Mumbai)** — the DPDP **Act** 2023 imposes no localisation and has **no "sensitive" or "critical" personal-data category** — that taxonomy lived in the 2019 Bill (cl. 3(36), cl. 33) and was deliberately dropped. §16 gives the government a **negative-list power**: it may notify countries to which transfer is restricted. No such list exists, and §16 itself is not yet in force (§§3-17 commence ~14 May 2027 per the 13 Nov 2025 notification).

  **But the Rules do create a conditional localisation hook, and it points straight at us.** **Rule 13(4) of the DPDP Rules 2025** (G.S.R. 846(E), notified 13 Nov 2025, in force ~14 May 2027) requires a **Significant Data Fiduciary** to ensure that personal data specified by the Central Government — on the recommendation of a MeitY-led committee — is processed subject to the restriction that **it and the traffic data pertaining to its flow are not transferred outside India**. No category has been specified yet. This matters because [ADR-0098](0098-dpdp-act-compliance-posture.md) deliberately designs the platform **as an SDF from day one**: if a specification lands, Rule 13(4) binds us, and the answer has to be routing rather than migration.

  Separately, sectoral localisation is already live and unaffected by any of the above: **RBI** (DPSS.CO.OD No.2785/06.08.005/2017-2018, 6 April 2018) requires payment-system data to be stored only in India, with foreign-leg copies permitted and offshore processing repatriated within 24 hours; **SEBI** CSCRF (Aug 2024, Annexure-J) and **IRDAI** (Maintenance of Insurance Records Regs 2015, reg. 3(7)) impose their own. None currently reaches a booking platform, but they are the reason "DPDP has no localisation" must never be shortened to "India has no localisation". Wearable data per [ADR-0064](0064-wearables-integration.md) is health-adjacent and treated conservatively, but that is our choice, not a DPDP category.

The decision is whether to:
- (a) **Single-region all-data-everywhere.** All user data lives in one region. Simplest. GDPR-violation for EU users unless that single region is in the EU. Note the direction: storing a US or Indian user's data *inside* the EU is not a Chapter V transfer at all and needs no SCC — SCCs govern **export** from the EEA, not import into it. What it does mean is that those users' data is fully in GDPR scope under Art. 3(1) because the processing is carried out **in the context of the activities of an establishment of the controller in the Union** (Art. 3(1)) — a test independent of the data subject's location or nationality (Recital 14). Note the trap in the other direction: if data later flows from an EU processor back to a third-country controller, *that* is a Chapter V transfer and needs an instrument, even though the data subjects are non-EU (EDPB Guidelines 05/2021, Example 6).
- (b) **Region-of-residence sharding.** User's data lives in their home region. Compliant but operationally heavier — multi-master writes across regions, catalog replication, identity federation.
- (c) **EU-default with regional opt-in.** All data in EU primary; non-EU users acknowledge EU storage at signup. Compliant with GDPR; DPDP biometric handling becomes a sensitive flag; CCPA largely unaffected.

Phase A of the deployment plan ([DESIGN.md Evolution](../DESIGN.md#evolution)) commits to a single primary database in MVP. The data-residency question is whether we bake awareness for (b) into the schema and deployment topology now, even if (b)'s operational complexity is deferred.

## Decision

**Phase A (MVP):** **EU-primary with multi-region architecture readiness.** The single Postgres primary lives in the EU region (Host A). All user data — including non-EU users — lives in EU primary in MVP. For MVP this puts EU users' data (Paris / Berlin / Rome) under EU-resident storage with the privacy-by-design controls of [ADR-0021](0021-compliance-posture.md) — the architecture is built against GDPR, which is not the same as a compliance claim, and that ADR governs what may be said about it. For non-EU users (Los Angeles / Mumbai) no transfer instrument is needed or possible — data sitting in the EEA is not an export — but their data is fully in GDPR scope under Art. 3(1), so they receive GDPR-grade handling by construction rather than by contract.

**Phase B/C:** **Activate regional sharding by `User.home_region`.** The schema invariant (`home_region` enum on `User` from [DESIGN.md](../DESIGN.md)) becomes load-bearing — JWT carries `region` claim; API gateway routes to region-local instance; user's PII never leaves their home region. Phase B enables this for `home_region = us` (Los Angeles) first when sustained traffic justifies the latency-and-isolation work; Phase C extends to `home_region = ap` (Mumbai) and any future regional expansion.

The MVP commitment is to make Phase B/C **a deployment-and-routing change**, not a data-model migration. Schema invariants are landed in Phase 1 even though the code that uses them lands later.

### Region taxonomy

The platform recognises three regions, each with its own primary deployment in the eventual full-geo-split:

| Region | Code | Locations served | Privacy regime(s) | Primary host (target) |
|---|---|---|---|---|
| **EU** | `eu` | Paris, Berlin, Rome (and other future EU cities) | GDPR (CNIL / BfDI / Garante Privacy as supervisory authorities) | EU host (Phase A primary) |
| **Americas** | `us` | Los Angeles (and other future US/CA cities) | CCPA/CPRA, plus state-specific (Colorado CPA, Connecticut CTDPA, etc., as added) | US host (Phase B target) |
| **APAC** | `ap` | Mumbai (and other future APAC cities) | DPDP, partial GDPR for biometric data | APAC host (Phase C target) |

`User.home_region` is set at registration based on `country_code` (with a country-to-region mapping table maintained as seed data) and is **immutable** after creation. A user changing residence becomes a new `User` row in the new region with explicit data-export-and-import flow per [ADR-0074](0074-soft-delete-pattern.md) GDPR-portability mechanics.

### What stays in the home region

Per-user **PII and behaviour data** is region-resident:

- `users` row (email, phone, name, locale, password hash, consent flags)
- `external_identities` (OAuth tokens, messenger identities)
- `bookings` (timing, pricing, attendance)
- `payments` references
- `audit_logs` for actions by this user
- `wearable_account` and time-series `wearable_activity` / `wearable_readiness` (DPDP-sensitive, GDPR-sensitive)
- `user_program` and `scheduled_session` (workout history)
- `interaction_log` for messenger conversations

These tables sit in the user's home-region Postgres. They never replicate cross-region.

### What replicates cross-region

**Catalog data** is global per tenant — needs to be visible everywhere a user might query. Replicates from a designated catalog-source-of-truth region (EU in MVP) to all other regions:

- `tenant` and `tenant_domain` (lifecycle global)
- `sport` (global controlled vocabulary, not tenant-scoped)
- `exercise` library (global controlled vocabulary)
- `service` definitions, `trainer` profiles, `location` definitions for *each* tenant
- `membership_plan` definitions
- `program_template` (when `visibility = tenant_network`)
- `dim_*` tables in the warehouse (analytical dimensions)

The replication mechanism is a **per-region outbox** + Debezium → the RabbitMQ event bus per [ADR-0079](0079-rabbitmq-topology.md) (one cluster spanning the three hosts, so no federation link is involved in Phase A; federation returns in Phase B/C when a region holds more than one host). Eventual consistency is acceptable for catalog (a new service appearing in EU within 30 seconds in APAC is fine; a new booking appearing in EU across regions is not — bookings stay region-local).

### Cross-region requests during MVP

Phase A: all writes go to EU primary. Reads can use regional Postgres replicas (read scalability), but data is sourced from EU. Cross-region replication is **streaming WAL** within Patroni cluster — not yet logical-region-aware.

Phase B onward: when `home_region = us` is activated, write traffic for US users is routed (by API gateway via JWT `region` claim) to the US primary (Host B). EU primary stops receiving US users' writes. Read replicas in EU can mirror US's catalog data via outbox bus, but cannot mirror US users' PII (data-residency boundary). Phase C activates the same shape for `home_region = ap` (Host C / APAC).

### Identity federation across regions

Cross-region identity is **federated**, not replicated:

- A user's US booking history is in the US region; their Indian booking history (if they later moved) is in APAC region — separate `User` rows with explicit data-export-and-port flow
- Authentication is region-aware: API gateway routes login by IP geo-location → if user's home region differs, gateway redirects to user's home region's auth endpoint
- Cross-region admin (e.g. tenant ops viewing all-region data for one tenant) uses a `platform_admin` role with **cross-region read-only** access to anonymised analytical aggregates in the warehouse — never cross-region OLTP read of PII

### GDPR specifics

For `home_region = eu`:
- All Article 12-22 rights honoured (access, rectification, erasure, portability, restriction, objection)
- Data Processing Agreements (DPAs) drafted with all sub-processors (cloud provider, observability vendors, payment providers, etc.) — **outside this deployment's scope**, but the contract templates are a future deliverable under `docs/compliance/` (directory not yet created)
- DPIAs (Data Protection Impact Assessments) for new features touching biometric / health data per [ADR-0064](0064-wearables-integration.md)
- Right-to-erasure implemented as soft-delete + 30-day GDPR-anonymisation per [ADR-0074](0074-soft-delete-pattern.md)
- Records of processing activities (Article 30) — generated automatically from schema introspection (not yet implemented; future work)
- Data breach notification (Article 33) — runbook in `docs/runbooks/data-breach-response.md` (not yet written; deferred to Phase 20 observability)

### CCPA/CPRA specifics for `home_region = us`

- Right-to-know, right-to-delete, right-to-opt-out-of-sale honoured via the same `/v1/me/*` endpoints as GDPR
- "Do Not Sell My Personal Information" link in tenant-customisable footer (UI-side concern; tenant operators implement)
- No data is "sold" in CCPA's technical definition (no third-party advertising data sales) — explicit policy in tenant terms

### DPDP specifics for `home_region = ap`

- Cross-border transfer readiness for Indian principals: **not a consent checkbox** — DPDP §16 makes restriction a government notification power, not a consent basis. We build the mechanism (`User.home_region` + per-region routing) so a country landing on the negative list is a configuration change, not a migration
- Wearables / biometric data treated as sensitive — additional consent flag per category, retention reduced to 12 months by default for Indian users
- Region-routing in Phase B/C serves both the §16 readiness above and sectoral localisation (RBI payment data, SEBI, IRDAI) should a future flow bring it into scope

### Inter-region cross-tenant queries

Cross-region cross-tenant analytical queries (e.g. "platform-wide MRR across all regions for all tenants") run **in the warehouse**, not in OLTP:

- Each region's CDC stream pseudonymises PII at the regional staging boundary per [ADR-0082](0082-warehouse-data-layers.md)
- Pseudonymised facts and dimensions replicate to a global warehouse (or per-region warehouses with cross-region federation queries via ClickHouse Distributed engine)
- `platform_admin` queries see pseudonymised data only — no PII crosses regions even in analytical paths

### Sub-processor catalog (deferred)

A real commercial deployment maintains a public sub-processor catalog (per GDPR Article 28). Within the reference deployment's scope this is planned as `docs/compliance/sub-processors.md`, to be created in the operational-documentation phase, listing:

- Cloud hosting provider
- Observability vendors (if managed Loki / Datadog ever adopted)
- LLM providers (OpenAI, Anthropic, Cohere, Google, etc.) per [ADR-0024](0024-multi-provider-chat-model-router.md) — relevant because user prompts may contain PII
- Payment providers per [ADR-0015](0015-payment-provider-abstraction.md)
- Email / SMS / push providers per [ADR-0057](0057-multi-messenger-ingress.md)

Each sub-processor's data-handling and contractual posture is a commercial deliverable — the contracts themselves are not part of this deployment.

## Consequences

**Easier:**

- **Phase B/C activation is a deployment+routing change, not a data-model migration.** `home_region` invariant in MVP schema means future regional sharding is operational, not architectural.
- **Residency obligations are enforced by the data model, not by policy documents.** `home_region` on every user record makes "which regime governs this row" a schema-level fact that queries and routing can act on, instead of a rule that has to be remembered.
- **Tenants targeting different regions get a coherent story.** A future enterprise tenant in India can be sold "your users' data stays in APAC" without architectural changes.
- **Data-breach blast radius is per-region, not global.** A compromise of EU primary does not expose APAC users.

**Harder:**

- **Operational complexity in Phase B/C is real.** Multi-master Postgres setups, cross-region routing, identity federation — none of these are free.
- **Catalog replication latency** affects the user experience — a service added in EU appears in APAC ~30 seconds later. Acceptable; documented in service-level expectations.
- **Cross-region testing surface multiplies.** Integration tests must cover region-aware routing, identity federation, catalog replication consistency. Test fixtures grow.
- **`home_region` immutability creates UX friction.** A user moving from France to India cannot trivially "change their home region" — they create a new account in the new region and use the data-portability flow to transfer history. Policy decision intentional but worth documenting in user-facing terms.
- **Backup-and-restore strategy is per-region.** Each region's Postgres has its own backup schedule, restore drill, and PITR window.

## Alternatives considered

### Single-region (EU) all-users

The naive simplification. Decision rejected because:

- No DPDP localisation requirement is breached by EU-primary storage — the Act does not impose one. What EU-primary storage *does* cost is latency for Indian users and a longer path to honouring a future §16 restriction; both are Phase B/C concerns, not compliance failures today
- Future commercial deployment requires architectural rewrite, not deployment change
- Every non-EU user keeps paying transcontinental latency, and a single-region outage is a total outage

Retrofitting `home_region` onto a populated schema is a data migration with legal exposure attached; carrying the field from the start costs a column and makes the later split operational rather than architectural.

### Single-region, relying on contractual mechanisms instead of architecture

All data in EU primary, with legal instruments carrying the compliance load. Decision rejected because — before anything else — **the instrument named here does not apply**: SCCs are an exporter's tool under GDPR Chapter V, and keeping non-EU users' data inside the EEA is not an export. Nothing needs to be papered; those users simply fall in GDPR scope under Art. 3(1). Setting that aside, the approach still fails:

- Contractual instruments are valid where they apply, but they are **not architecture** — they are legal documents, and no clause moves the bytes
- A contractual mechanism does not move the bytes: sensitive-category data still sits outside the jurisdiction that claims it, and the latency and blast-radius problems remain untouched
- A real commercial deployment would still want regional sharding for latency and disaster-isolation reasons

### Per-tenant data residency choice

Each tenant operator chooses where their tenant's data lives ("Forma Network → EU only", "Atlas Network → US only"). Decision deferred — useful enterprise feature but adds tenant-onboarding complexity. Future work; the current `tenant.region` field is a placeholder for this.

### Full multi-master Postgres across regions

Each region's primary accepts writes; cross-region writes synchronise via Postgres logical replication or BDR (Bi-Directional Replication). Decision rejected for MVP because:

- Bi-directional Postgres replication has known consistency issues at edges (conflicting writes to the same row in two regions)
- The active-active pattern in [ADR-0031](0031-active-active-application-deployment.md) is application-active-active with a single Postgres primary, which is operationally simpler
- Phase B activates an asymmetric multi-master (US primary writes US users; EU primary writes everyone else) — partial multi-master, where each row has a unique home region and conflicts cannot occur

If a future requirement demands full multi-master OLTP, CockroachDB / YugabyteDB / Citus are revisited as Postgres-compatible alternatives.

### CDN-edge data caching with home-region authority

User data partially cached at CDN edge for read latency, with all writes going to home region. Decision deferred — Cloudflare Workers KV could implement this, but it adds a third tier of consistency to reason about. Keep simple in MVP; revisit if real traffic demands it.
