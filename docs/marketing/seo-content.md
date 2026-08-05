# SEO and content strategy

**Language:** English · [Русский](seo-content.ru.md)

## SEO posture

SportLegion competes for **operator-side keywords** (operator searching for booking software) and **member-side keywords** (member searching for facilities, classes, sports). Operator-side dominates the SEO investment because operator acquisition unlocks member acquisition at scale.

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

- "[Competitor] vs SportLegion" landing pages for: Mindbody, Glofox, Cult.fit, ClassPass, TeamUp, Eversports, MarianaTek
- Each page: honest comparison (don't lie), feature-by-feature, where we win and where competitors win, pricing comparison

### Long-tail content

- "How to manage gym member retention"
- "WhatsApp marketing for fitness operators in India"
- "GST compliance for digital fitness services"
- "GDPR compliance for European gym chains"
- "Multi-location fitness chain operations: a complete guide"
- "Wearable integration for personal trainers"

## Member-side keyword targeting

Lower direct investment; benefits from operator-side traffic via tenant facility pages.

- "[Sport] near me" — auto-served via tenant facility pages
- "Yoga studio in [City]"
- "Cricket nets [City]"
- "Padel courts [City]"

Tenant facility pages structured for local SEO (city + sport + facility name in title; structured data via JSON-LD).

## Content marketing pillars

### Pillar 1: Operator excellence

Long-form articles on running a multi-location fitness business:

- Pricing strategy for fitness operators
- Member retention metrics that matter
- Hiring and managing personal trainers
- Class scheduling optimisation
- Equipment lifecycle management
- Insurance and liability for fitness operators

### Pillar 2: Technology in fitness

Operator-facing tech content:

- AI in fitness recommendation
- Wearable integration patterns
- WhatsApp Business for member communication
- Choosing payment processors (UPI for India, Stripe for global)
- Building a member referral programme

### Pillar 3: Compliance and operations

Region-specific compliance content:

- GST/OIDAR for fitness SaaS in India
- GDPR for European fitness operators
- DPDP Act readiness checklist
- Insurance requirements per region
- Safety standards for fitness facilities

### Pillar 4: Sport-specific content

Member-facing content driving organic search:

- Sport beginner guides (with city-specific facility links)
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
- Weekly newsletter to opt-in operators
- Monthly research report (proprietary data from platform analytics — anonymised, aggregated)
- Quarterly "State of [Region] Fitness" report

## Content distribution

- Owned: blog on company website, email newsletter, in-app announcements
- Earned: industry publications (IHRSA Now, Athletic Business, Fitness Industry News), guest posts
- Paid: minimal — content is the long-tail SEO play, not paid amplification

## SEO technical requirements

- Server-side-rendered or pre-rendered pages (Next.js / Nuxt / similar) for crawlability
- Structured data (JSON-LD) on facility pages, sport-category pages, event pages
- hreflang tags for per-locale variants (EN-US, EN-GB, FR-FR, DE-DE, EN-IN, HI-IN)
- Sitemap per locale
- Per-locale canonical URLs
- Page speed: Core Web Vitals all-green target on every published page
- HTTPS-only; HSTS; clean URL structure (`/sport/cricket/bangalore/`, not `/?sport=cricket&city=bangalore`)

## Localisation strategy

Content is **localised, not translated**:

- US content uses American idioms, US-specific examples, USD pricing
- UK content uses British spelling and idioms, GBP pricing
- DE/FR/ES content adapted (not just translated) by native speakers
- IN content has separate Hindi and Indian-English variants; Hindi content not English-translated, native-authored
- Country examples relevant ("Bangalore traffic", not "Mumbai traffic" for a Bangalore-focused piece)

## Measurement

Per-content piece tracked:

- Organic visits over time
- Keyword rank for target keywords
- Engagement (time on page, scroll depth)
- Conversion to operator demo / signup
- Backlinks earned

Per-region content investment ROI tracked via attribution per [ADR-0107](../adr/0107-marketing-service-bounded-context.md) attribution module.

## Editorial discipline

- All content reviewed for brand-voice fidelity per [brand-guidelines.md](brand-guidelines.md)
- All content fact-checked against platform realities (no fictional features)
- All content compliance-reviewed by DPO for jurisdiction-specific content
- All content includes appropriate CTAs without being salesy

## See also

- [README.md](README.md) — overall marketing strategy
- [brand-guidelines.md](brand-guidelines.md) — voice and tone
- [gtm-playbook-us.md](gtm-playbook-us.md) / [eu](gtm-playbook-eu.md) / [in](gtm-playbook-in.md) — per-region context for content
- [channel-matrix.md](channel-matrix.md) — distribution channels
