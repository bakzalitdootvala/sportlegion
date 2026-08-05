# 0109. Global sport catalog with tenant-level selection — "find your sport, anywhere"

- **Status:** Proposed
- **Date:** 2026-05-17
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-17 — Proposed (formalises the global-catalog product positioning that emerges from the multi-region expansion; replaces any implicit assumption that the catalog should be region-filtered).

## Context

The platform serves operators and end users in three regions (EU + US + IN as of this sweep) with significantly different sport popularity profiles:

- **IN**: Cricket, Kabaddi, Kho-Kho, Field Hockey, Badminton (massive), Football (turf 5/7-a-side growing), Yoga (origin), Carrom, Squash
- **US**: American Football, Basketball, Baseball, Ice Hockey, Tennis, CrossFit, Golf, Pickleball
- **EU**: Football (soccer), Rugby, Tennis, Cycling, Skiing, Petanque (FR), Handball, Padel
- **Olympic disciplines** (universal): Swimming, Athletics, Gymnastics, Weightlifting, Rowing, Cycling, etc.

A naive design would region-filter the catalog: IN tenants see Indian sports, US tenants see American sports, EU tenants see European sports. This pattern is common, intuitive, and **wrong** for this product.

Two scenarios reveal why:

1. **Cross-cultural users**: an Indian software engineer relocates to San Francisco and wants to keep playing cricket. With region-filtered catalog, the platform doesn't show cricket facilities in SF (which exist in the Bay Area's large Indian-diaspora community). The user goes elsewhere.

2. **Tourism / business travel**: a Frenchman attending a conference in Bangalore wants to find a Petanque court (yes, there are some). Region-filtered catalog hides them. The platform fails the use case.

3. **Operator flexibility**: a multi-sport facility complex in Mumbai wants to offer American Football for the international school market. Region-filtered catalog won't let them list it.

The right model: **truly global catalog**. Every sport exists everywhere as a category. Tenant operators select which sports they actually offer at their facility. End users discover what's available *through* tenants, not through region filters.

This becomes the platform's **product positioning slogan**: **"Find your sport, anywhere in the world."**

## Decision

**The sport catalog is a single global registry. Every sport is available as a category in every region. Tenant operators select a subset at facility-onboarding time to indicate what their facility actually offers. End-user search is constrained by what tenants offer in the user's location, not by region-bucketed defaults.**

### Catalog model

Single global table:

```
sports (global registry)
├── id (e.g. CRICKET, KABADDI, AMERICAN_FOOTBALL, FIELD_HOCKEY, YOGA, ...)
├── name (i18n: en, hi, ru, fr, ...)
├── category (team_sport | racket | combat | aquatic | wellness | ...)
├── olympic_status (summer_olympic | winter_olympic | non_olympic)
├── typical_session_duration_minutes (default; overridable per tenant)
├── typical_resource_type (court | field | mat | studio | pool | ...)
├── popularity_signal (jsonb; not a filter but informational)
└── ... (no country_code field; sport is sport)
```

The catalog targets ~80-100 sports at MVP, expandable. Initial seed includes:

- All summer + winter Olympic disciplines
- Major regional non-Olympic sports (Kabaddi, Kho-Kho, Pétanque, Bocce, Faustball, Sambo, Pickleball, etc.) — picked from the platform-follows-the-player principle; sport availability is universal, never region-filtered
- Cross-cutting fitness modalities (CrossFit, HIIT, yoga variants, Pilates, spinning)
- Racket sports (Badminton, Tennis, Squash, Padel, Pickleball)
- Combat sports (BJJ, MMA, Boxing, Kickboxing, Karate, Taekwondo, Judo, Wrestling, Sambo)

### Tenant selection at onboarding

Tenant operator goes through facility onboarding:

1. "What sports does your facility offer?" multi-select from full catalog
2. For each selected: "What resources do you have?" (e.g. Cricket → "1 net practice cage, 1 bowling machine, 1 turf wicket")
3. For each selected: confirm or override the typical session duration ("Cricket coaching at our facility: 90 minutes")
4. For each selected: pricing tier per [ADR-0108](0108-per-region-pricing-policy.md)

Selection saved to `tenant_sport_offering` table linking `tenant_id` to selected `sport_ids`.

### End-user discovery

User browses sport catalog:

- **Search "cricket"**: returns all tenants in user's geo-radius that offer cricket — works for an American user near a cricket-offering tenant in their city, even though they're in the US
- **Browse by category**: shows the global category list; selecting one reveals tenants offering it nearby
- **No "this sport isn't available in your region" UX** — that message is replaced by "no facilities offering this nearby" if zero results

### "Find your sport, anywhere" implementation

The slogan operationalises as:

- **Universal catalog browse** — user in Mumbai can browse "American Football" and see (e.g.) one local tenant that offers it
- **Travel use case** — user travelling to Bangalore for work can search Petanque in Bangalore before they arrive; if any tenant offers it, they find it
- **Cross-cultural discovery** — Indian engineer in SF finds local cricket community via cricket-offering tenants there

### Search experience

`sportlegion_search` per [ADR-0092](0092-search-engine-elasticsearch-primary.md) indexes per-tenant sport offerings:

- Index `sportlegion-services-{tenant_id}` includes `sport_id` field
- Cross-tenant search aggregates results by sport for the user's location
- Faceted filters: sport, distance, price, instructor, time-of-week
- Per-locale analyzer per [ADR-0092](0092-search-engine-elasticsearch-primary.md): English, French, German, Italian, Hindi (Devanagari) — plus Russian (Snowball) for the diaspora across all locations

### Marketing positioning

`docs/marketing/brand-guidelines.md` enshrines:

> **Tagline: "Find your sport, anywhere."**
> 
> SportLegion exists to remove geography as a barrier between athletes and the sports they love. An Indian moving to Chicago should find cricket. A Brazilian in Berlin should find capoeira. A German in Bangalore should find handball. **Sports have no borders. We follow the player.**

Marketing campaigns per [ADR-0107](0107-marketing-service-bounded-context.md) emphasise this positioning. Cross-cultural discovery becomes a viral hook — "I found cricket in San Francisco through SportLegion" is shareable content.

### Catalog evolution

New sports added periodically:

- Operator request: tenant operators can request new sports via admin
- Cultural events: Ultimate Kho Kho League launching → Kho-Kho added to catalog
- Olympic admissions: Breaking added when it became Olympic; Cricket added back when restored
- Regional staples: Carrom added when serving IN tenants seriously

Each addition is a database migration + i18n strings + categorisation; no service changes.

### Per-tenant override

Some sports have facility-specific variants:

- Cricket: practice nets vs full pitch
- Yoga: Hatha, Vinyasa, Hot Yoga, Aerial — facility selects which variants offered
- CrossFit: standard vs CrossFit Affiliate certified

Variants captured as sub-categories within sport-id, selectable per-tenant.

### Internationalisation of sport names

Sport names rendered in user's locale:

- Cricket: "Cricket" (en), "क्रिकेट" (hi), "Крикет" (ru), "Cricket" (fr)
- Kabaddi: "Kabaddi" (en), "कबड्डी" (hi), "Кабадди" (ru), "Kabaddi" (fr)
- American Football: "American Football" (en), "अमेरिकी फुटबॉल" (hi), "Американский футбол" (ru), "Football américain" (fr)
- Yoga: "Yoga" (en), "योग" (hi), "Йога" (ru), "Yoga" (fr)

Stored as `i18n` JSONB column on `sports` table per [ADR-0013](0013-i18n-via-jsonb.md).

### Sport metadata (informational, not filtering)

The `popularity_signal` JSONB column carries informational metadata:

- Estimated regional popularity (low/medium/high per region) — not used for filtering, just for ranking when results are tied
- Olympic status — used for "Olympic sports" curated browse view
- Typical resource requirements — informs tenant onboarding wizard suggestions

Crucially, no field on `sports` filters out a sport from a region. The popularity signal might affect ranking but never visibility.

## Consequences

**Easier:**

- **Coherent product positioning** — "find your sport, anywhere" becomes a real, defensible product story, not a marketing slogan with a region-filter contradiction underneath
- **Cross-cultural use cases work** — Indian-in-US, French-in-IN, German-in-IN scenarios all functional out-of-box
- **Operator flexibility** — multi-sport facilities can list whatever they offer without platform-imposed regional bias
- **Catalog evolution simple** — new sports added globally; operators in any region can pick them up immediately
- **Marketing differentiation** — vs Cult.fit (IN-specific), Mindbody (US/EU), Glofox (EU), the global posture is genuinely distinctive

**Harder:**

- **Onboarding wizard depth** — tenant operator faces a long sport-selection list (~80-100 options); UX must handle this gracefully (search-as-you-type, category drill-down, defaults based on facility type)
- **Discovery surface design** — for a user in a cricket-poor region (e.g. Helsinki), searching "cricket" returns sparse results; product UX must handle "no nearby results, here's the closest" well
- **i18n burden** — every sport needs translation in every supported locale; ~100 sports × 4 locales = 400 strings, growing
- **Sport metadata curation ongoing** — popularity signals, resource requirements, typical durations need periodic review

## Alternatives considered

### Region-filtered catalog (the rejected approach)

Decision rejected — see Context. Kills cross-cultural use case, fails travel use case, restricts operator flexibility, contradicts product positioning.

### Region defaults with tenant freeform addition

Considered — region default-selection at tenant onboarding (IN tenant defaults include Kabaddi, Badminton, Yoga; EU defaults include Football, Tennis, Padel) but tenant can add any sport. Decision: **rejected as primary** because defaults still bias the catalog and create confusion about what's "really" available; clean global registry without regional defaults is cleaner.

We do allow optional onboarding-wizard suggestions ("Operators in your region commonly offer:") as gentle nudge, not as filter.

### Per-region catalog clones

Decision rejected — three duplicated catalogs to maintain; updates have to go to all three; cross-region search becomes federated query nightmare.

### Sport-as-tags model (instead of categorical)

Decision rejected — tags are too freeform; we want curated catalog with consistent naming/ranking/i18n. Categorical with controlled vocabulary is cleaner.

## See also

- [ADR-0010](0010-external-id-catalog-import.md) — catalog import flow accommodates global registry
- [ADR-0013](0013-i18n-via-jsonb.md) — i18n storage model
- [ADR-0061](0061-sport-catalog.md) — sport catalog primitives (this ADR refines the global-vs-regional question)
- [ADR-0062](0062-session-formats.md) — session format primitives that map to sport×duration×resource
- [ADR-0066](0066-class-capacity-waitlist-skill-levels.md) — class capacity per sport
- [ADR-0067](0067-equipment-and-resource-booking.md) — resource booking aligned to sport's typical resources
- [ADR-0073](0073-multi-tenancy-organization.md) — per-tenant sport selection
- [ADR-0087](0087-multi-region-data-residency.md) — region routing operates orthogonally to catalog (data residency by `home_region`; catalog is global)
- [ADR-0092](0092-search-engine-elasticsearch-primary.md) — search engine indexes per-tenant sport offerings
- [ADR-0107](0107-marketing-service-bounded-context.md) — marketing positioning leverages "find your sport, anywhere"
