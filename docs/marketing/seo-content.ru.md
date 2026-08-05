# SEO and content strategy

**Язык:** [English](seo-content.md) · Русский

## SEO posture

SportLegion competes за **operator-side keywords** (operator searching for booking software) и **member-side keywords** (member searching for facilities, classes, sports). Operator-side dominates SEO investment потому что operator acquisition unlocks member acquisition at scale.

## Operator-side keyword targeting

### High-intent keywords (per region)

**US (English)**:

- "gym management software" / "gym booking software"
- "yoga studio software" / "yoga studio scheduling"
- "fitness studio booking platform"
- "Mindbody alternative"
- "ClassPass for operators"
- "boutique fitness software"

**EU**:

- DE: "Fitnessstudio Software", "Yogastudio Buchungssystem", "Glofox Alternative"
- FR: "logiciel salle de sport", "logiciel studio yoga", "Mindbody France"
- ES: "software gimnasio", "reservas estudio yoga", "alternativa Mindbody"

**IN (English + Hindi)**:

- "gym software India" / "fitness booking app India"
- "Cult.fit alternative" / "Cult.fit for partner gyms"
- "yoga studio software India"
- "जिम सॉफ्टवेयर" / "fitness booking platform"
- "WhatsApp booking gym India"

### Comparison keywords

- "[Competitor] vs SportLegion" landing pages для: Mindbody, Glofox, Cult.fit, ClassPass, TeamUp, Eversports, MarianaTek
- Каждая page: honest comparison (не lie), feature-by-feature, где мы win и где competitors win, pricing comparison

### Long-tail content

- "How to manage gym member retention"
- "WhatsApp marketing for fitness operators in India"
- "GST compliance for digital fitness services"
- "GDPR compliance for European gym chains"
- "Multi-location fitness chain operations: a complete guide"
- "Wearable integration for personal trainers"

## Member-side keyword targeting

Lower direct investment; benefits от operator-side traffic через tenant facility pages.

- "[Sport] near me" — auto-served через tenant facility pages
- "Yoga studio in [City]"
- "Cricket nets [City]"
- "Padel courts [City]"

Tenant facility pages structured для local SEO (city + sport + facility name в title; structured data через JSON-LD).

## Content marketing pillars

### Pillar 1: Operator excellence

Long-form articles на running multi-location fitness business:

- Pricing strategy для fitness operators
- Member retention metrics that matter
- Hiring and managing personal trainers
- Class scheduling optimisation
- Equipment lifecycle management
- Insurance and liability для fitness operators

### Pillar 2: Technology in fitness

Operator-facing tech content:

- AI in fitness recommendation
- Wearable integration patterns
- WhatsApp Business для member communication
- Choosing payment processors (UPI для India, Stripe для global)
- Building member referral programme

### Pillar 3: Compliance and operations

Region-specific compliance content:

- GST/OIDAR для fitness SaaS in India
- GDPR для European fitness operators
- DPDP Act readiness checklist
- Insurance requirements per region
- Safety standards для fitness facilities

### Pillar 4: Sport-specific content

Member-facing content driving organic search:

- Sport beginner guides (с city-specific facility links)
- Training programme templates per sport
- Equipment recommendations
- Travel guides ("playing cricket in San Francisco", "yoga retreats in India")

### Pillar 5: Brand storytelling

The "find your sport, anywhere" narrative:

- Profiles of cross-cultural members ("how this Indian engineer kept his cricket habit moving to Berlin")
- Operator success stories
- Sport history in unexpected places

## Content production cadence

- 2-3 long-form articles per week per region (US, EU, IN)
- Weekly newsletter для opt-in operators
- Monthly research report (proprietary data из platform analytics — anonymised, aggregated)
- Quarterly "State of [Region] Fitness" report

## Content distribution

- Owned: blog на company website, email newsletter, in-app announcements
- Earned: industry publications (IHRSA Now, Athletic Business, Fitness Industry News), guest posts
- Paid: minimal — content является long-tail SEO play, не paid amplification

## SEO technical requirements

- Server-side-rendered или pre-rendered pages (Next.js / Nuxt / similar) для crawlability
- Structured data (JSON-LD) на facility pages, sport-category pages, event pages
- hreflang tags для per-locale variants (EN-US, EN-GB, FR-FR, DE-DE, EN-IN, HI-IN)
- Sitemap per locale
- Per-locale canonical URLs
- Page speed: Core Web Vitals all-green target на каждой published page
- HTTPS-only; HSTS; clean URL structure (`/sport/cricket/bangalore/`, не `/?sport=cricket&city=bangalore`)

## Localisation strategy

Content **localised, не translated**:

- US content использует American idioms, US-specific examples, USD pricing
- UK content использует British spelling and idioms, GBP pricing
- DE/FR/ES content adapted (не just translated) native speakers
- IN content имеет separate Hindi и Indian-English variants; Hindi content не English-translated, native-authored
- Country examples relevant ("Bangalore traffic", не "Mumbai traffic" для Bangalore-focused piece)

## Measurement

Per-content piece tracked:

- Organic visits over time
- Keyword rank для target keywords
- Engagement (time on page, scroll depth)
- Conversion to operator demo / signup
- Backlinks earned

Per-region content investment ROI tracked через attribution по [ADR-0107](../adr/0107-marketing-service-bounded-context.md) attribution module.

## Editorial discipline

- Все content reviewed for brand-voice fidelity по [brand-guidelines.ru.md](brand-guidelines.ru.md)
- Все content fact-checked против platform realities (no fictional features)
- Все content compliance-reviewed DPO для jurisdiction-specific content
- Все content includes appropriate CTAs без being salesy

## См. также

- [README.ru.md](README.ru.md) — overall marketing strategy
- [brand-guidelines.ru.md](brand-guidelines.ru.md) — voice and tone
- [gtm-playbook-us.ru.md](gtm-playbook-us.ru.md) / [eu](gtm-playbook-eu.ru.md) / [in](gtm-playbook-in.ru.md) — per-region context для content
- [channel-matrix.ru.md](channel-matrix.ru.md) — distribution channels
