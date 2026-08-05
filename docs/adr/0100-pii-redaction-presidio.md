# 0100. PII redaction for LLM egress — Microsoft Presidio with custom recognisers

- **Status:** Proposed
- **Date:** 2026-05-08
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-08 — Proposed (design pass for India region; the LLM egress pattern needs explicit privacy-aware preprocessing as the platform scales across DPDP, GDPR, and CCPA regimes — global decision, not IN-only).

## Context

The AI assistant in `sportlegion_ai` (per [ADR-0016](0016-rag-as-langgraph-stategraph.md), [ADR-0028](0028-multi-agent-role-decomposition.md)) calls external LLM providers (Anthropic, OpenAI per [ADR-0024](0024-multi-provider-chat-model-router.md)). Each call carries some amount of user context — booking history, conversation transcripts, profile preferences, possibly wearable health data — into the LLM provider's environment.

Most user context contains **PII**: names, email addresses, phone numbers, addresses, payment-card-token references, government IDs (Aadhaar / PAN / GSTIN in India; SSN in US; passport numbers anywhere). For a platform under multiple privacy regimes (DPDP, GDPR, CCPA), sending raw PII to external LLM providers raises concerns:

- **Provider data-retention practices**: Anthropic and OpenAI both default to *not* training on API traffic (with Enterprise tier guarantees), but they may temporarily process and log requests. PII traversing those logs is a real surface.
- **Cross-border transfer**: even when the destination provider is "permitted" under DPDP's negative-list model (per [ADR-0098](0098-dpdp-act-compliance-posture.md)), minimising the volume of PII crossing borders is good defence-in-depth.
- **Compliance disclosure simplification**: telling auditors "we redact PII before LLM egress" is materially stronger than "we send raw PII but our provider has good practices".
- **Breach blast-radius reduction**: if the LLM provider had a hypothetical breach, redacted prompts are less harmful than raw prompts.

The standard industry pattern for this is **PII redaction at egress** — replace named entities with placeholders before LLM call, then **rehydrate** placeholders inside the platform's trust boundary on the response.

The reference implementation is **Microsoft Presidio**, an **MIT-licensed** open-source library specifically built for PII detection and anonymisation. Presidio's built-in registry is much broader than the global basics (names, emails, phones, credit cards, IBAN) — it already ships country-specific recognisers for India, Italy, Germany, Spain, the UK, the US, Poland and Finland — and it has a clean extension pattern for whatever it does not cover.

The decision is global — applies to all LLM egress regardless of user region. The practical work is therefore mostly **enabling and configuring** the right built-in recognisers for our jurisdictions, and writing custom ones only for the genuine gaps (Indian IFSC and PIN code; French NIR). Recognisers for other markets can be added incrementally.

## Decision

**Microsoft Presidio is integrated into `sportlegion_ai` as the standard PII redaction layer for all LLM egress. Presidio's built-in country recognisers are enabled for our jurisdictions — India (`IN_AADHAAR`, `IN_PAN`, `IN_GSTIN`, `IN_VOTER`, `IN_PASSPORT`), Italy (`IT_FISCAL_CODE`, `IT_VAT_CODE`), Germany (`DE_TAX_ID`, `DE_ID_CARD`) — and `PhoneRecognizer` is configured with the `IN` region. Only three custom recognisers are written, for entities Presidio genuinely does not cover: `IN_IFSC`, `IN_PIN_CODE`, and `FR_NIR`. Redaction is applied on the way out; rehydration on the way back inside the trust boundary.**

### Architectural placement

In `sportlegion_ai`:

```
sportlegion_ai/
├── privacy/
│   ├── presidio_engine.py          # analyzer + anonymizer setup; enables the built-in
│   │                               # country recognisers and registers PhoneRecognizer
│   │                               # with the IN region added
│   ├── recognisers/                # ONLY entities Presidio has no built-in for
│   │   ├── india_ifsc.py           # IFSC bank code [A-Z]{4}0[A-Z0-9]{6}
│   │   ├── india_pin_code.py       # 6-digit postal code, first digit != 0
│   │   ├── france_nir.py           # NIR (numéro de sécurité sociale) 13+2-digit + checksum
│   │   └── ...                     # extensible per market
│   ├── redactor.py                 # high-level redact / rehydrate API
│   └── audit.py                    # log redaction events for compliance
```

### Redact-call-rehydrate flow

```
User context (raw)
    │
    ▼
[Redactor]
    │  Presidio Analyzer + Anonymizer
    │  Replace entities with deterministic placeholders
    │  Persist mapping in-memory keyed by request_id
    ▼
Redacted prompt → [LLM provider]
    │
    ▼
LLM response (still placeholdered)
    │
    ▼
[Rehydrator]
    │  Replace placeholders back with original values
    │  Discard mapping (memory-only, TTL on request lifecycle)
    ▼
User-facing response (rehydrated)
```

The placeholder mapping **never persists**. It exists only for the duration of the request (in process memory, scoped to the conversation turn).

### Built-in Presidio entity coverage

Presidio's built-in registry is the starting point, and it is deliberately reproduced in full here — an abbreviated list invites reimplementing recognisers that already exist.

**Global:**

- **PERSON** (names) — uses spaCy NER
- **EMAIL_ADDRESS**, **URL**, **IP_ADDRESS**, **MAC_ADDRESS**, **UUID**
- **PHONE_NUMBER** (via `phonenumbers`; regions are configurable — see below)
- **CREDIT_CARD** (Luhn check), **IBAN_CODE**, **CRYPTO** (wallet addresses)
- **LOCATION** (city, country, address), **DATE_TIME**
- **NRP** (nationality, religious, political affiliation — sensitive)
- **MEDICAL_LICENSE**

**Country-specific (the part that matters for our jurisdictions):**

| Country | Built-in entities |
|---|---|
| **India** | `IN_PAN`, `IN_AADHAAR`, `IN_GSTIN`, `IN_VOTER`, `IN_PASSPORT`, `IN_VEHICLE_REGISTRATION` |
| **Italy** | `IT_FISCAL_CODE` (Codice Fiscale), `IT_VAT_CODE` (Partita IVA), `IT_IDENTITY_CARD`, `IT_DRIVER_LICENSE`, `IT_PASSPORT` |
| **Germany** | `DE_TAX_ID`, `DE_TAX_NUMBER`, `DE_ID_CARD`, `DE_PASSPORT`, `DE_SOCIAL_SECURITY`, `DE_HEALTH_INSURANCE`, `DE_KFZ`, `DE_HANDELSREGISTER`, `DE_PLZ` |
| **Spain** | `ES_NIF`, `ES_NIE`, `ES_PASSPORT` |
| **UK** | `UK_NHS`, `UK_NINO`, `UK_PASSPORT`, `UK_POSTCODE`, `UK_DRIVING_LICENCE`, `UK_VEHICLE_REGISTRATION` |
| **US** | `US_SSN`, `US_PASSPORT`, `US_DRIVER_LICENSE`, `US_BANK_NUMBER`, `US_ITIN`, `US_NPI`, `US_MBI` |
| **Poland / Finland** | `PL_PESEL`, `FI_PERSONAL_IDENTITY_CODE` |

**France has no built-in country recogniser** — the only real gap among our launch jurisdictions.

The engine is configured with an explicit allowlist of entities per region rather than "everything on": every enabled entity is a redaction the LLM will not see, and over-broad enabling degrades assistant quality for no privacy gain.

### Region-specific recognisers — Indian entity types

Presidio ships India recognisers out of the box, so these are **enabled, not rewritten**:

- **`IN_AADHAAR`** — 12 digits with Verhoeff checksum validation; placeholder `<AADHAAR>`
- **`IN_PAN`** — `[A-Z]{5}[0-9]{4}[A-Z]` with character-class validation (5th char encodes holder type); placeholder `<PAN>`
- **`IN_GSTIN`** — full 15-character format with state-code prefix + PAN-format middle + entity-code + 'Z' fixed + checksum; placeholder `<GSTIN>`
- **`IN_VOTER`** — EPIC (Electoral Photo Identity Card) number; placeholder `<IN_VOTER>`
- **`IN_PASSPORT`** — Indian passport number; placeholder `<IN_PASSPORT>`

Two Indian entities have **no** built-in equivalent and are the only custom recognisers written for the IN market:

- **`IN_IFSC`** — `[A-Z]{4}0[A-Z0-9]{6}` (Indian bank routing code); placeholder `<IFSC>`
- **`IN_PIN_CODE`** — 6 digits where first ≠ 0; placeholder `<IN_PINCODE>`

**Indian phone numbers are configuration, not code.** Presidio's `PhoneRecognizer` wraps the `phonenumbers` library and defaults to `supported_regions = ("US", "UK", "DE", "FE", "IL")` — India is simply absent from that default, which is why raw `+91` numbers slipped through. The fix is to register the recogniser with `IN` added to its regions, not to write an `IN_PHONE` recogniser:

```python
registry.add_recognizer(
    PhoneRecognizer(supported_regions=("US", "UK", "DE", "FE", "IL", "IN", "FR", "IT"))
)
```

Matches surface as the standard `PHONE_NUMBER` entity with placeholder `<PHONE_NUMBER>`; there is no separate `IN_PHONE` / `EU_PHONE` type to maintain.

### Region-specific recognisers — EU entity types (Italy, Germany, France)

Per [ADR-0021](0021-compliance-posture.md) the triad includes France/Germany/Italy as launch-tenant locations. Italy and Germany are **already covered by Presidio's built-in registry**, so those are enabled rather than reimplemented:

- **`IT_FISCAL_CODE`** — this *is* the Codice Fiscale: 16 alphanumeric characters with deterministic structure (3-letter surname code + 3-letter name code + 5-char DOB-and-sex + 4-char place-of-birth + 1-char checksum); placeholder `<CODICE_FISCALE>`. Italy's universal taxpayer identifier — present on healthcare, banking, and any government interaction.
- **`IT_VAT_CODE`** — this *is* the Partita IVA: 11 digits with Luhn-style checksum (Italian VAT number); placeholder `<PARTITA_IVA>`. Relevant for B2B invoicing and any tenant-side operator data.
- **`DE_ID_CARD`** — Personalausweis, the German national ID card number (post-November 2010 format); placeholder `<PERSONALAUSWEIS>`. Most common government ID for German users.
- **`DE_TAX_ID`** — Steuerliche Identifikationsnummer, 11 digits with checksum; placeholder `<STEUER_ID>`. Permanent personal tax ID issued at birth — high-sensitivity per BfDI guidance. (`DE_TAX_NUMBER`, the separate business Steuernummer, is enabled alongside it for operator-tenant data.)

**France is the one real gap** — Presidio ships no French country recogniser, so exactly one EU custom recogniser is written:

- **`FR_NIR`** — French social security number (Numéro d'Inscription au Répertoire), 13 digits + 2-digit checksum; placeholder `<FR_NIR>`. CNIL classifies NIR as a high-sensitivity identifier with restricted lawful processing bases.

EU phone numbers need no custom recogniser either — `FR` and `IT` are added to `PhoneRecognizer`'s regions the same way `IN` is (see above); `DE` is already in the default set.

`FR_NIR`, `IN_IFSC` and `IN_PIN_CODE` implement the `EntityRecognizer` interface from `presidio-analyzer`, with regex + validator + context-words for higher precision (e.g. `numéro de sécurité sociale`, `NIR`; `IFSC`, `branch code`). The built-in recognisers already carry their own context terms — we tune their `score` thresholds rather than replace them.

### Hindi NER

For Hindi text (Devanagari script), the standard Presidio spaCy English model does not detect names. Both models below are self-hosted and produce Presidio-compatible `RecognizerResult` objects.

**Decision — a two-model local stack, no network call in this path:**

- **Hindi → a HiNER-finetuned model.** HiNER is a 109k-sentence, 2.2M-token Hindi NER corpus with 11 entity types; models finetuned on it reach **F1 ≈ 0.83** on Hindi, against ≈ 0.55-0.65 for the general Indic models. Hindi carries the overwhelming majority of our Indian volume (Mumbai launch tenant, `hi-IN` is Tier-1 per [ADR-0116](0116-i18n-architecture.md)), so the best available model goes where the volume is.
- **Other Indian languages → AI4Bharat IndicNER** as the general fallback: one model covering Assamese, Bengali, Gujarati, Hindi, Kannada, Malayalam, Marathi, Oriya, Punjabi, Tamil, Telugu. Lower F1, but it is coverage we would otherwise not have at all.

**An LLM is deliberately excluded from this path — this is the load-bearing constraint of the whole ADR.** Calling any hosted model (Sarvam's chat API, or anything else) to *find* the PII means transmitting the unredacted text to a third party in order to decide what to hide from third parties. That defeats the purpose of the redaction boundary entirely and would silently invert [ADR-0087](0087-multi-region-data-residency.md)'s residency guarantee: the raw text would cross the boundary before the redactor ever ran. The detector therefore runs **in-process, on our hosts, always** — accuracy is traded away before the boundary is.

_(Sarvam AI is not an option here despite being our Indic-language provider elsewhere: it exposes no NER endpoint at all — its API surface is chat, translation, transliteration, STT, TTS and language identification — and even if it did, the constraint above would rule it out.)_

### What gets redacted vs what doesn't

**Always redacted before LLM egress:**

- Names (first, last, full)
- Email addresses
- Phone numbers (any format)
- Physical addresses
- IDs (Aadhaar, PAN, GSTIN, IFSC, SSN, passport, driver licence)
- Bank account numbers, IBAN, IFSC
- Credit card / debit card numbers (these should never reach the LLM in the first place per [ADR-0093](0093-india-payment-providers.md), but defence-in-depth)
- IP addresses
- Date of birth
- Geographic coordinates (lat/lng if precise)

**Conditionally redacted (configurable):**

- City names — useful context for the LLM ("recommend something near Bangalore"), but identifying. Kept by default; redacted on opt-in.
- Sport / activity preferences — generally not PII, but can be sensitive (medical-related: yoga for back-pain). Kept by default.
- Wearable metrics (HR, sleep, recovery) — health-adjacent PII. Aggregated into ranges before egress (HR=72 → "low resting HR"); raw values not sent.

**Not redacted:**

- Generic catalog data (sport names, class types, equipment names)
- Tenant-public information (gym name when discussing recommendations at that gym)
- Time references in human-readable form ("last Tuesday")

### Rehydration

After LLM response, before sending to user:

```
"Hi <PERSON_001>, your booking at <LOCATION_001> is confirmed for <DATE_001>."
    │
    ▼ rehydrate
"Hi Aarav, your booking at YogaHouse Indiranagar is confirmed for Tuesday May 12 at 7pm."
```

The placeholder index is per-request-scoped; the mapping exists in process memory, not in any persistent store. Rehydration is mandatory before user-visible response.

### Audit trail

`sportlegion_ai` owns no relational store ([ADR-0072](0072-database-per-service.md)), so the AI service does not write these rows itself — it emits a `ai.redaction.recorded` event, and the owning service persists it alongside the interaction it belongs to ([ADR-0011](0011-interaction-log-vs-audit-log.md)). Every redaction event recorded as:

- `request_id`
- `tenant_id`
- `user_id`
- `entity_types_detected` (list of types redacted; *not* the values)
- `count_per_type` (e.g. PERSON: 2, EMAIL_ADDRESS: 1, PHONE_NUMBER: 1, IN_AADHAAR: 1)
- `llm_provider` (anthropic | openai | sarvam)
- `timestamp`

This is the algorithmic-accountability evidence that DPO can produce on audit per [ADR-0098](0098-dpdp-act-compliance-posture.md).

### Performance impact

Presidio adds latency to LLM calls — measured at ~10-50ms per call depending on context size, dominated by spaCy NER pass. For real-time conversational latency budgets ([docs/quality-targets.md](../quality-targets.md): first-token ≤2.5s p95), this is negligible.

For batch / offline workloads (per [ADR-0041](0041-openai-batch-api-for-offline-workflows.md)), redaction is amortised across the batch.

### Failure modes

- **False positives** (Presidio over-redacts): user-facing experience degrades ("Hi <PERSON>, your <LOCATION> booking ..." reaches user without proper rehydration). Mitigation: rehydration is mandatory; if mapping lookup fails, error out rather than send unrehydrated text.
- **False negatives** (Presidio misses an entity): privacy violation. Mitigation: regular review of LLM provider logs (where allowed) for unredacted PII patterns; expand custom recognisers proactively.
- **Presidio dependency outage** (e.g. spaCy model fails to load): system enters degraded mode where AI features are disabled rather than fallback-to-no-redaction. Fail-closed posture.

### LLM provider configuration

Each LLM provider is configured to **not retain or train on API requests**:

- **Anthropic API**: enable Zero Data Retention (ZDR) at organisation level; documented in `docs/compliance/llm-provider-data-retention.md`
- **OpenAI API**: opt out of training via API account settings; data retention reduced to 30 days for abuse monitoring
- **Sarvam**: per [ADR-0101](0101-multi-region-llm-routing-sarvam.md) — IN-region inference, terms cover non-retention

These are *additional* privacy layers on top of Presidio redaction. Defence-in-depth.

### Right to erasure cross-reference

When a user exercises right-to-erasure ([ADR-0098](0098-dpdp-act-compliance-posture.md)):

- Conversation transcripts deleted from the `interactions` table ([ADR-0011](0011-interaction-log-vs-audit-log.md)) and from the AI service's Redis working memory
- LLM provider logs (where retained) deleted via provider's data-deletion API where supported (Anthropic ZDR; OpenAI's data-deletion request)
- Redaction audit log retained (no PII in it; just entity counts)

## Consequences

**Easier:**

- **Defensible privacy posture for LLM egress** — auditable, demonstrable redaction at scale.
- **Compliance simplification across DPDP / GDPR / CCPA** — same redaction layer, regulator-agnostic.
- **Breach blast-radius reduction** — hypothetical LLM-provider breach affects redacted prompts, not raw PII.
- **Algorithmic-accountability evidence** — redaction audit log feeds the DPO's audit deliverables per [ADR-0098](0098-dpdp-act-compliance-posture.md).

**Harder:**

- **Latency overhead** ~10-50ms per LLM call. Acceptable but real.
- **Recogniser inventory needs ongoing maintenance** — but mostly as *configuration*: new markets are usually a matter of enabling Presidio's built-ins and adding a region to `PhoneRecognizer`. Custom code is written only where Presidio has a genuine gap (today: `IN_IFSC`, `IN_PIN_CODE`, `FR_NIR`). Presidio upgrades must be checked for newly added built-ins that supersede our custom ones.
- **False-positive / false-negative tuning** — ongoing review of redaction quality; not a one-time setup.
- **LLM utility marginally reduced** — LLM has slightly less context to work with (no actual user names, etc.); we've measured this as minor.

## Alternatives considered

### Send raw PII to LLM providers (rely on provider's privacy guarantees)

Decision rejected — single-layer privacy posture; no defence in depth; audit story weaker; breach blast-radius larger.

### Roll our own PII detection (custom regex + NER)

Decision rejected — Presidio is the proven reference implementation; rolling our own duplicates years of community work without adding value.

### Use a commercial PII redaction service (e.g. BigID, Securiti)

Decision rejected — an additional vendor commitment for a capability Presidio already handles well at the reference deployment's scale. Could be revisited at much larger enterprise scale.

### Skip redaction for "low-PII" calls (don't redact when context is mostly catalog data)

Decision rejected — the discrimination is brittle (catalog data often references user-supplied content); easier and safer to redact uniformly with conservative recognisers.

### LLM-on-prem (eliminate egress entirely)

Decision deferred — Sarvam open-sourced 30B/105B models per [ADR-0101](0101-multi-region-llm-routing-sarvam.md); self-hosted Sarvam removes egress for the IN-Indic-routed path. Hardware/operational cost not currently justified for primary path; could be enabled in a future phase if compliance requirements escalate.

## See also

- [ADR-0012](0012-log-payload-sanitisation.md) — same minimisation philosophy applied to logs
- [ADR-0016](0016-rag-as-langgraph-stategraph.md) — AI pipeline that wraps Presidio
- [ADR-0024](0024-multi-provider-chat-model-router.md) — LLM provider routing where Presidio sits in front
- [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) — related security posture for tool-calling
- [ADR-0029](0029-ai-security-posture.md) — broader AI security framing
- [ADR-0093](0093-india-payment-providers.md) — payment data isolation (never reaches LLM)
- [ADR-0098](0098-dpdp-act-compliance-posture.md) — DPDP scope and audit trail
- [ADR-0099](0099-multi-jurisdiction-breach-response.md) — breach response when redaction fails
- [ADR-0101](0101-multi-region-llm-routing-sarvam.md) — Sarvam routing for IN-Indic paths
