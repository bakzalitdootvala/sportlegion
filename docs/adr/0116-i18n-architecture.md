# 0116. Internationalisation (i18n) architecture

- **Status:** Accepted
- **Date:** 2026-05-24
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-24 — Accepted (consolidates the i18n strategy that has been accumulating across [ADR-0013](0013-i18n-via-jsonb.md) (storage), [ADR-0104](0104-timezone-handling-invariant.md) (timezone), [ADR-0024](0024-multi-provider-chat-model-router.md) + [ADR-0101](0101-multi-region-llm-routing-sarvam.md) (LLM routing per language), [ADR-0092](0092-search-engine-elasticsearch-primary.md) (per-locale analyzers), [ADR-0109](0109-global-sport-catalog.md) (sport catalog i18n), and the brand-guidelines per-locale voice — into one explicit i18n architecture document; closes the gaps around locale negotiation, translation workflow, formatting standards, RTL support, language-detection strategy, and per-locale fallback chains).

## Context

The platform is **inherently international**:
- 3-region active-active deployment (EU + US + IN per [ADR-0087](0087-multi-region-data-residency.md))
- Multi-tenant operators in dozens of countries
- Global sport catalog accessible everywhere ("find your sport, anywhere" per [ADR-0109](0109-global-sport-catalog.md))
- AI assistant routing by detected language (per [ADR-0101](0101-multi-region-llm-routing-sarvam.md))
- Brand voice per locale (per `docs/marketing/brand-guidelines.md`)
- Marketing campaigns in user's preferred language

Up to this point, **i18n decisions have been made piecemeal** as each ADR addressed its slice. This works but creates gaps:

- Where is the canonical list of supported locales declared?
- How does a user end up with a particular locale at runtime — Accept-Language header? Profile setting? Tenant default? Geo-IP?
- What is the locale-fallback chain when content is missing in the requested locale?
- Who maintains translation strings and through what workflow?
- How are dates / numbers / currency formatted per locale? (covered partially in [ADR-0104](0104-timezone-handling-invariant.md) and brand-guidelines but not in code)
- Pluralisation rules per locale (English has 2 CLDR plural categories, Russian has 4 — `one`/`few`/`many`/`other` — Arabic has 6)?
- RTL (right-to-left) support — ever planned?
- Search analyzer assignment per locale — automated based on user locale or explicitly tenant-configured?

This ADR closes the gaps with explicit answers.

## Decision

**The platform implements a comprehensive i18n architecture with: (1) explicit supported-locale list; (2) deterministic locale-negotiation chain at request entry; (3) JSONB-based content storage per [ADR-0013](0013-i18n-via-jsonb.md); (4) ICU MessageFormat via `PyICU` for pluralisation/gender, with `babel` for date/number/currency formatting — two libraries, two responsibilities; (5) translation workflow via self-hosted Weblate; (6) RTL-readiness scaffolded but not implemented until a triad-region requires it; (7) language detection via lingua-language-detector for AI conversations and user-locale defaults.**

### Supported locales (canonical list)

#### Tier 1 — first-class, fully translated, comprehensive QA

| Locale | Language | Region | Why first-class |
|---|---|---|---|
| `en-US` | English | United States | Engineering default; product fallback for all gaps |
| `en-GB` | English | United Kingdom | EU operator-tenants prefer British spelling |
| `fr-FR` | French | France | EU triad region (Paris launch tenant); native operator-tenant base |
| `de-DE` | German | Germany | EU triad region (Berlin launch tenant); native operator-tenant base |
| `it-IT` | Italian | Italy | EU triad region (Rome launch tenant); native operator-tenant base |
| `es-ES` | Spanish | Spain | EU growth (Madrid / Barcelona future expansion); culturally adjacent to Italian/French operator UX |
| `hi-IN` | Hindi | India | IN triad region (Mumbai launch tenant); mother tongue for **528,347,193** per Census 2011 in the broad grouping — which absorbs 56 named mother tongues including Bhojpuri and Rajasthani — of which **322,230,097** report Hindi proper. Adding second- and third-language speakers (138.9M + 24.3M, Table C-17) gives **~692M total** |
| `en-IN` | English | India | IN triad region; business-default (urban India) |
| `ru-RU` | Russian | Diaspora across all locations | Substantial Russian-speaking communities across our locations — roughly **2.5M** people in Germany speak Russian wholly or partly at home (Destatis Mikrozensus 2023). Berlin's own community is estimated at **150,000-250,000** (Club Dialog, 2018 — no official statistic exists, since most hold German passports), concentrated in Marzahn-Hellersdorf, Reinickendorf, Charlottenburg-Wilmersdorf and Mitte, with a further 17,000+ in Lichtenberg. Plus Paris, Rome and Los Angeles; project-team native language |

#### Tier 2 — declared, basic translation, community-maintained

| Locale | Language | When activated |
|---|---|---|
| `pt-BR` | Portuguese | Brazil | Future LATAM expansion |
| `es-MX` | Spanish | Mexico | Future LATAM expansion |
| `pl-PL` | Polish | EU growth (Poland) |
| `nl-NL` | Dutch | EU growth (Netherlands) |
| `ta-IN` | Tamil | India south expansion |
| `te-IN` | Telugu | India south expansion |
| `bn-IN` | Bengali | India east expansion |
| `mr-IN` | Marathi | India west expansion |

#### Tier 3 — placeholder support; render in `en-US` until activated

Reserve locale codes; UI shows `en-US` content + a banner "translation in progress". Activation is per-locale opt-in with operator-tenant or community contribution.

#### Out of scope (current)

- **RTL languages** (Arabic, Hebrew, Urdu, Persian) — see "RTL readiness" section below
- **Other markets** — placeholder slots reserved for future expansion when triad extends

### Locale negotiation chain

When a request arrives at any platform endpoint, the locale is determined by walking the chain in order. First non-null wins:

```
1. Explicit query param           ?lang=hi-IN
2. User profile preference        users.preferred_locale
3. JWT claim                       jwt["locale"]
4. Tenant default                  tenants.default_locale
5. Accept-Language header          parsed via BCP 47
6. Geo-IP region default           IN-resident → en-IN
7. Platform fallback               en-US
```

Each step:

- **Step 1**: explicit override; useful for testing and language switcher
- **Step 2**: persisted user preference; survives across sessions
- **Step 3**: short-lived; useful when user identity precedes profile load
- **Step 4**: per-tenant brand language (a yoga studio in Bangalore defaults its members to `hi-IN` even if Accept-Language says `en-US`)
- **Step 5**: BCP 47 quality-weighted parsing (`Accept-Language: hi-IN,hi;q=0.9,en;q=0.8` → prefer `hi-IN`)
- **Step 6**: geo-IP from Cloudflare `CF-IPCountry` header; useful for unauthenticated landing-page traffic
- **Step 7**: ultimate fallback so a request never errors due to unknown locale

The resolved locale is stored as `request.state.locale` and passed to every downstream service via the JWT `locale` claim or HTTP header `Accept-Language`.

### Locale-fallback chain (content-side)

Some content rows have only partial translations (e.g. an Indian gym-operator hasn't translated their custom service descriptions to French yet). At render time:

```
1. Requested locale                 hi-IN
2. Same language, any region        hi-*    (prefix match over stored keys)
3. Tier 1 locale, same region       en-IN
4. Platform fallback                en-US   (guaranteed present by the CHECK constraint)
```

**Step 2 is a prefix match, not a key lookup.** [ADR-0013](0013-i18n-via-jsonb.md) requires every stored key to be a full BCP 47 locale — `hi-IN`, never bare `hi` — so a `.get("hi")` can only ever miss, which would make the step dead code. It scans stored keys for any whose language subtag matches, so a request for `hi-IN` against a row holding only `hi-Latn-IN` resolves there instead of falling through to English.

Example: user requests `te-IN` (Telugu) for a service description holding only `en-IN` and `hi-IN`:

- Try `te-IN` → not present
- Try any `te-*` key → none stored
- Try Tier 1 same region → `en-IN` ✅ → return
- Otherwise → `en-US`

User-facing fallback is silent; observability metric `i18n_fallback_used_total{requested_locale, served_locale}` tracks frequency to identify translation gaps.

### Storage strategy (per [ADR-0013](0013-i18n-via-jsonb.md))

User-provided translatable content (service titles, class descriptions, recovery notes, sport variants per facility) stored as **JSONB column** with locale keys:

```sql
title_i18n jsonb NOT NULL DEFAULT '{}',
description_i18n jsonb NOT NULL,
CHECK (title_i18n ? 'en-US')  -- the platform fallback key, mandatory
```

Example:
```json
{
  "en-US": "Yoga Class",
  "hi-IN": "योग कक्षा",
  "fr-FR": "Cours de Yoga",
  "ru-RU": "Йога"
}
```

Read pattern (Python):
```
title = (
    title_i18n.get(requested_locale)
    or first_by_language(title_i18n, language_of(requested_locale))  # prefix match, not .get("hi")
    or title_i18n.get(tier1_same_region(requested_locale))
    or title_i18n["en-US"]                                          # CHECK-guaranteed, so no `or` tail
)
```

Encapsulated in `sportlegion_common.i18n.resolve(field_i18n, requested_locale)` shared library.

### UI strings (NOT in JSONB)

Application UI strings (button labels, error messages, marketing-copy templates) are NOT user-customisable; they are **engineering-controlled translations**. Stored in:

- Per-language `messages/<locale>.json` files (one per locale)
- Format: ICU MessageFormat for pluralisation, gender, number formatting

Example `messages/hi-IN.json`:
```json
{
  "auth.signup.welcome": "स्पोर्टलीजन में आपका स्वागत है, {name}!",
  "booking.confirmed.message": "{date, date, long} को आपकी बुकिंग की पुष्टि हो गई है।",
  "booking.count.summary": "{count, plural, one {1 बुकिंग} other {# बुकिंग}}",
  "currency.format": "{amount, number, ::currency/INR precision-integer}"
}
```

**Two libraries with two distinct jobs — this is the part that is routinely got wrong:**

| Library | Responsibility | What it is *not* |
|---|---|---|
| **`PyICU`** | Parses and renders **ICU MessageFormat** — `{count, plural, one {…} other {…}}`, `select`, gender, nested arguments. Python bindings to ICU4C | Not a formatting-helpers library; we don't use it for plain date/number output |
| **`babel`** | Locale-aware **date / number / currency / percent / list** formatting, driven by CLDR data, plus gettext-style catalogue tooling | **`babel` does not implement ICU MessageFormat.** It has no MessageFormat parser; feeding it `{count, plural, …}` does nothing useful. This is the misconception this table exists to kill |

So the split is:

- **Pluralisation and gender per locale's CLDR rules** (English: one/other; Russian: one/few/many/other; Arabic: zero/one/two/few/many/other) — **`PyICU`**
- **Number formatting** (1,000 vs 1.000 vs 1 000 per locale) — **`babel.numbers`**
- **Currency formatting** (Indian lakh-grouping `1,49,900` vs Western `149,900`; per [ADR-0114](0114-database-schema-discipline.md)) — **`babel.numbers`**
- **Date formatting** (`Intl.DateTimeFormat` server-side equivalent) — **`babel.dates`**
- **Relative time** ("3 hours ago" / "il y a 3 heures" / "3 घंटे पहले") — **`babel.dates.format_timedelta`**

Both read the same CLDR data, so the two paths agree on locale conventions.

**Deployment consequence — `PyICU` is not pure Python.** It is a C-extension binding against the system ICU library: the build stage needs `libicu-dev` + `pkg-config`, and the runtime image needs the matching `libicu` shared objects. That is a real constraint on the container base image (image size, and ICU major-version skew between build and runtime breaks the extension at import time), unlike `babel`, which is pure Python and ships its own CLDR snapshot. Pinned in the image spec, not left to chance.

**`fluent.runtime` (Mozilla Fluent) was considered** as an ICU-free alternative with no system dependency. Rejected: Fluent's syntax is not ICU MessageFormat, so the message catalogues would not be portable to the ICU-based tooling the web frontend will use when it lands, and Weblate's ICU checks would not apply.

### Translation workflow

**Self-hosted Weblate** as translation management system:

- **Source of truth**: `messages/en-US.json` in repo (engineering-controlled)
- **Translators** work in Weblate web UI; translations sync to repo via Weblate Git integration
- **Pull request** opened automatically for each translation batch; merged after engineering review
- **Continuous sync**: every commit to `en-US.json` notifies Weblate; translators see new strings within minutes
- **Quality checks**: Weblate flags untranslated strings, fuzzy matches, placeholder mismatches, length anomalies

Weblate runs as one of the 9 services? No — it's an **internal admin tool**, not a customer-facing service. Runs as standalone container on one host (host A as default), accessed via bastion. Deferred deployment until first non-engineering translator joins.

The managed-service alternative is weighed under [Alternatives considered](#use-a-managed-i18n-service-crowdin-lokalise-phrase).

### Locale-aware formatting standards

Per [ADR-0114](0114-database-schema-discipline.md) (DB schema discipline) + this ADR:

| Concept | Format per locale | Implementation |
|---|---|---|
| **Date display** | `MM/DD/YYYY` (en-US), `DD/MM/YYYY` (en-GB/fr-FR/en-IN), `DD.MM.YYYY` (de-DE/ru-RU) | `babel.dates.format_date(d, format='short', locale=locale)` |
| **Datetime display** | Locale-conventional with timezone | `babel.dates.format_datetime(dt, locale=locale, tzinfo=user_tz)` |
| **Number** | `1,000.00` (en), `1 000,00` (fr), `1.000,00` (de), `1,00,000.00` (en-IN — lakh) | `babel.numbers.format_decimal(n, locale=locale)` |
| **Currency** | `$1,500.00` (USD), `1 500,00 €` (EUR), `₹1,49,900.00` (INR), `₽1 500,00` (RUB) | `babel.numbers.format_currency(amount, currency, locale=locale)` |
| **Percent** | `25%` (en), `25 %` (fr) | `babel.numbers.format_percent(p, locale=locale)` |
| **Relative time** | "3 hours ago", "il y a 3 heures", "3 घंटे पहले" | `babel.dates.format_timedelta(delta, locale=locale, granularity='hour')` |
| **List join** | "A, B, and C" (en), "A, B et C" (fr), "A, B और C" (hi) | `babel.lists.format_list(items, locale=locale)` |

UTC always at storage / wire layer per [ADR-0104](0104-timezone-handling-invariant.md); locale-formatting only at render layer (web frontend, email templates, push notification body, SMS, WhatsApp message body).

### Per-locale ElasticSearch analyzer (per [ADR-0092](0092-search-engine-elasticsearch-primary.md))

Search-engine indexes have per-tenant + per-locale analyzers:

| Locale | ElasticSearch analyzer | Notes |
|---|---|---|
| `en-US`, `en-GB`, `en-IN` | `english` | Snowball stemming, English stop-words |
| `fr-FR` | `french` | Snowball + asciifolding for diacritics |
| `de-DE` | `german` | Snowball + decompounding |
| `es-ES` | `spanish` | Snowball + asciifolding |
| `hi-IN` | `hindi` | Built-in, **no plugin required** — ES ships the `hindi` language analyzer in `analysis-common`, chaining IndicNormalizationFilter + HindiNormalizationFilter + HindiStemmer. The `analysis-icu` plugin (which provides `icu_tokenizer`) is an *optional* upgrade for cross-script collation, not a prerequisite; see [ADR-0092](0092-search-engine-elasticsearch-primary.md) |
| `ru-RU` | `russian` | Snowball |
| `bn-IN` | built-in `bengali` analyzer | Ships in `analysis-common`; activated when the locale activates |
| `ta-IN`, `te-IN`, `mr-IN` | `icu_analyzer` (**`analysis-icu` plugin required**) | ElasticSearch ships **no** built-in analyzer for Tamil, Telugu or Marathi — Hindi and Bengali are the only Indic languages it covers in-tree. Activating any of these three changes the ElasticSearch image build, which is why it is called out here rather than discovered at activation time |

Search query routes through analyzer that matches user's resolved locale; cross-locale fuzzy match via `ngram` fallback.

### AI conversation language routing (per [ADR-0101](0101-multi-region-llm-routing-sarvam.md))

`lingua-language-detector` runs at conversation start and per-turn for short conversations:

- **Hindi/Indic detected** → route to **Sarvam-105B** (Indic-tuned chat model, IN-region inference — Saaras is Sarvam's *speech* model, not the chat endpoint)
- **English/non-Indic** → route to **Anthropic Claude** (primary) or **OpenAI GPT** (fallback)
- **Hinglish (code-mixed)** → route to **Sarvam** (best at Hinglish)
- **Below confidence threshold** → default to Anthropic (safe default)

Routing decision cached per conversation via Redis (no per-turn re-detection within same conversation).

### Tenant-side branding strings

Tenant operators can override platform UI strings for their tenant brand context:

```sql
CREATE TABLE tenant_branding_strings (
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    string_key text NOT NULL,        -- e.g. "auth.signup.welcome"
    locale text NOT NULL,            -- e.g. "hi-IN"
    value text NOT NULL,
    PRIMARY KEY (tenant_id, string_key, locale)
);
```

Render order: tenant override → platform default for locale → platform default for fallback chain.

Use case: an Indian fitness chain wants to use "नमस्ते {name}!" instead of platform default "स्वागत है {name}!" — tenant configures the override; their members see the branded greeting.

### Sport catalog i18n (per [ADR-0109](0109-global-sport-catalog.md))

Sport names stored in `sports.name_i18n jsonb` with all Tier 1 locales mandatory; Tier 2 optional with fallback. Maintenance burden = **120 seeded sports** ([ADR-0061](0061-sport-catalog.md)) × **9 Tier 1 locales** (`en-US`, `en-GB`, `fr-FR`, `de-DE`, `it-IT`, `es-ES`, `hi-IN`, `en-IN`, `ru-RU`) = **1 080 strings** to translate, growing with both axes. Both factors move independently — adding a locale costs 120 strings, adding a sport costs 9 — so the figure is recomputed rather than remembered.

### RTL readiness

The architecture **does not implement RTL today** but is **scaffolded** for it:

- All UI strings stored as Unicode (no LTR assumption in storage)
- All `style=` declarations use logical properties (`margin-inline-start` instead of `margin-left`) when frontend lands
- All HTML templates include `dir="ltr"` attribute explicitly (so adding `dir="rtl"` for Arabic when activated is a single config change)
- All test fixtures include at least one RTL string (Hebrew sample) to catch breakage early
- `babel.Locale.parse(locale).text_direction` returns `'ltr'` or `'rtl'`; the UI consults it to emit the right `dir=` attribute

Activating RTL = translation effort + frontend CSS audit + QA pass. ~2-3 weeks for one RTL locale (Arabic). Not on roadmap until a triad-region requires it.

### Performance considerations

- **Locale-aware formatting** is fast: `babel` is pure Python but its CLDR lookups are cached per locale, and `PyICU` calls straight into ICU4C. Negligible overhead per request either way
- **JSONB i18n column reads** add ~5% query time vs flat columns; accepted for the maintenance benefit
- **ElasticSearch per-tenant index count** is `tenants × indexed entities × active locales` — a triple product, not a linear growth. At 9 Tier-1 locales and 6 indexed entities that is ~54 indexes per tenant, which is the number that triggers per-locale index consolidation rather than a per-locale index
- **Translation file load** at service startup (single-pass, cached in memory); no per-request file I/O

### Observability

Per-locale metrics exposed:
- `i18n_locale_resolved_total{locale, source}` — how many requests resolved to which locale via which step in the chain
- `i18n_fallback_used_total{requested_locale, served_locale}` — translation gaps surface as alerts when fallback rate > 5%
- `i18n_string_missing_total{string_key, locale}` — UI string with no translation (and no fallback) — alerts immediately
- `ai_language_routing_total{detected_language, routed_provider}` — Sarvam vs Claude/GPT split

Dashboards in Grafana per [ADR-0110](0110-log-storage-loki-clickhouse.md).

### Compliance interaction

- **DPDP** (India): Hindi UI / Hindi terms-of-service is recommended (not strictly required) for IN users; we do this anyway
- **GDPR**: privacy notice in user's locale is good practice; we provide for all Tier 1 locales
- **CCPA**: English suffices for US legal compliance; we provide en-US + en-GB
- **Quebec language laws (Bill 96)**: would require Canadian French (`fr-CA`); not active until Canadian operator-tenant onboards

### What this ADR explicitly does NOT cover

- **Right-to-left language implementation** (only readiness scaffolding) — separate ADR when activated
- **Translator workflow management** beyond "use Weblate" — operational doc in `docs/i18n.md`
- **Frontend internationalisation** (when the web frontend lands) — separate ADR informed by framework choice (Next.js / Nuxt / SvelteKit i18n libraries differ)
- **Voice / IVR localisation** (per [ADR-0105](0105-voice-ivr-exotel-fallback.md): Hindi + English natively; Tamil/Telugu via Sarvam STT/TTS planned)

## Consequences

**Easier:**

- **Single source of truth** for i18n across all 9 services
- **Locale fallback** is silent and observable — translation gaps surface as metrics
- **Tenant branding** customisation native to the architecture, not bolt-on
- **AI routing** integrated with locale resolution
- **RTL ready** when business requires
- **Compliance-aligned**: locale-correct privacy notices, terms-of-service
- **Translation workflow** professionalised (Weblate vs ad-hoc spreadsheets)

**Harder:**

- **Translation maintenance** scales with locale count — each new Tier 1 locale = ongoing translator commitment
- **JSONB i18n columns** cost ~5% read overhead vs flat columns
- **Tenant-branding override layer** adds rendering complexity (3-step lookup at render time)
- **Weblate operations** (when activated) — one more tool to maintain, even if internal-only
- **AI conversation re-detection** at language-shift mid-conversation — edge case requires handling

## Alternatives considered

### Hard-code English-only, deal with i18n later

Decision rejected — international positioning is core to the product (per [ADR-0109](0109-global-sport-catalog.md) "find your sport, anywhere"). Retrofitting i18n into a unilingual codebase is significantly more expensive than building it right.

### Use a managed i18n service (Crowdin, Lokalise, Phrase)

Decision considered. Self-hosted Weblate matches the open-source stack pattern used everywhere else here, and keeps the translation corpus — which contains tenant-branded strings — inside the same trust boundary as the rest of the data. Crowdin is defensible wherever translator throughput and reviewer ergonomics outweigh keeping the toolchain self-hosted; that trade does not tip here at 9 locales and a single maintainer. Reversible decision; a future ADR can swap it.

### Per-language separate JSONB fields (`title_en`, `title_fr`, `title_hi`)

Decision rejected — adding a new locale becomes a schema migration. JSONB single column scales to N locales without DDL change.

### Per-language separate tables

Decision rejected — same problem as above plus join overhead on every read.

### `gettext` (.po files) for UI strings

Decision considered as alternative to ICU MessageFormat / JSON. ICU MessageFormat won because: (a) JSON files easier to integrate with frontend (when web lands), (b) ICU pluralisation rules handle Russian/Arabic better than gettext's `ngettext`, which only knows a single plural expression per catalogue, (c) Python has a solid ICU path via **`PyICU`** (bindings to ICU4C) — note that this is *not* `babel`: `babel` covers gettext plus CLDR-driven date/number/currency formatting and has no ICU MessageFormat parser at all. Two libraries, split by responsibility, both mature, both over the same CLDR data.

### Skip pluralisation, accept English-style "1 booking / 2 bookings"

Decision rejected — Russian users see "2 бронирования" not "2 бронирование", Arabic users see proper agreement. Pluralisation is a respect-the-user issue, not a niche.

## See also

- [ADR-0013](0013-i18n-via-jsonb.md) — JSONB i18n storage (this ADR codifies the broader strategy)
- [ADR-0024](0024-multi-provider-chat-model-router.md) — multi-LLM router that routes by language
- [ADR-0073](0073-multi-tenancy-organization.md) — `tenants.default_locale` field
- [ADR-0087](0087-multi-region-data-residency.md) — `User.home_region` complementary to `User.preferred_locale`
- [ADR-0092](0092-search-engine-elasticsearch-primary.md) — per-locale ES analyzers
- [ADR-0101](0101-multi-region-llm-routing-sarvam.md) — Sarvam routing for Indic
- [ADR-0104](0104-timezone-handling-invariant.md) — UTC storage / locale-aware render
- [ADR-0107](0107-marketing-service-bounded-context.md) — per-locale marketing campaigns
- [ADR-0109](0109-global-sport-catalog.md) — sport name i18n via JSONB
- [ADR-0114](0114-database-schema-discipline.md) — schema rules including i18n column conventions
- [docs/i18n.md](../i18n.md) — practical engineering reference (this ADR's operational companion)
- [docs/marketing/brand-guidelines.md](../marketing/brand-guidelines.md) — voice and tone per locale
