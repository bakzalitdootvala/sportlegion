# GTM playbook — European Union

**Language:** English · [Русский](gtm-playbook-eu.ru.md)

## Positioning for EU tenants

**Primary message**: "Privacy-by-design fitness platform built for EU data residency and data-subject rights, with international member portability — the European choice for operators with cross-border members."

**Differentiator vs Glofox / Mindbody EU**: both are established products with real customers; the difference we claim is scope, not quality. Neither is built around a member who trains in three countries in one year, which is the case SportLegion is designed for. SportLegion positions as **European-built compliance discipline meeting global member reach**.

## ICP (Ideal Customer Profile)

- **Primary (launch tenants)**: independent fitness chains in our three launch cities — **Paris (FR)**, **Berlin (DE)**, **Rome (IT)** — 3-30 locations each
- **Secondary**: yoga / pilates / boutique fitness studio chains across DACH (DE/AT/CH), France, Italy, UK, Netherlands, Spain
- **Tertiary**: padel / squash / racquet sport clubs (padel boom in ES/FR/IT)

## Value proposition pillars

1. **GDPR-by-design** — data subject rights endpoints, consent management, DPA-ready breach response (per [ADR-0099](../adr/0099-multi-jurisdiction-breach-response.md))
2. **EU data residency** — primary cluster in EU, member data stays in EU by default per [ADR-0087](../adr/0087-multi-region-data-residency.md)
3. **"Find your sport, anywhere"** — German moving to Bangalore for work finds your handball-style equivalent; Frenchman in NYC finds petanque; Italian relocating to LA finds bocce community
4. **Multi-language native** — EN / FR / DE / IT / ES first-class (HI for IN tenants, RU for diaspora opt-in); locale-correct from signup
5. **Glofox-class core operator UX** — slot booking, class management, freeze/pause, referrals
6. **Native EU payment rails** — Stripe + **SEPA Direct Debit** across all three EU launch locations (per [ADR-0068](../adr/0068-subscription-billing.md)); `Lastschrift` default in Berlin, `prélèvement automatique` co-equal in Paris, SDD/RID co-equal in Rome — local consumer payment cultures respected
7. **Modern AI assistant** — privacy-respecting (PII redacted at egress per [ADR-0100](../adr/0100-pii-redaction-presidio.md), with EU-specific recognisers for Codice Fiscale, Personalausweis, NIR)

## Pricing positioning

- Per-location monthly subscription in EUR
- VAT-inclusive display per region per [ADR-0108](../adr/0108-per-region-pricing-policy.md)
- Annual subscription option with cooling-off period documented (CRD 2011/83/EU Art. 9)
- 14-day free trial standard

## Channel strategy (acquisition)

- **Google Ads**: per-country, per-language ("logiciel salle de sport" FR, "Fitnessstudio Software" DE, etc.)
- **Industry presence**: FIBO Cologne, EuropeActive
- **Content**: SEO-optimised content per language; blog on GDPR for fitness operators (high-value lead magnet)
- **Direct sales** for chains > 5 locations; channel-partner sales via Glofox-alternatives positioning
- **Partnerships**: EU payment providers (Stripe EU, Adyen, Mollie), wearable EU partner programs

## Compliance obligations

- Privacy-by-design scaffolding built against GDPR per [ADR-0021](../adr/0021-compliance-posture.md) — one regulation, **three supervisory authorities** for our launch geography (CNIL in France, BfDI/BlnBDI in Germany, Garante Privacy in Italy). The claim is the architecture, not a certification: that ADR is the reference for what may and may not be said externally
- Per-country DPA breach notification within 72h per [ADR-0099](../adr/0099-multi-jurisdiction-breach-response.md)
- DSA / DMA awareness for content on platform (out of scope for booking SaaS; informational)
- NIS2 incident reporting where classified per ADR-0099 (DE/FR/IT all transposed; thresholds vary)
- 14-day cooling-off period on subscriptions per consumer-protection rules (uniform across EU)
- VAT registration per country (~€10k threshold typically for cross-border services); rates differ — FR 20%, DE 19%, IT 22%

## Key competitors

- **Glofox**, **Mindbody**, **TeamUp**, **Eversports**, **Bsport**

Deliberately no one-line characterisations. Ownership, headquarters and pricing posture in this market change often enough that a bullet written today is wrong within a year, and a stale claim about a competitor is the kind of error that is both easy to check and embarrassing to be caught on. Per [brand-guidelines.md](brand-guidelines.md), we do not mock competitors — they exist, they have customers, and we win on merit. Any comparative claim that reaches live copy needs a dated source at the moment it is written.

## Differentiator messaging per launch geography

### Germany (Berlin) — DE

> **SportLegion ist für das Mitglied gebaut, das in drei Ländern trainiert** — Ihr Mitglied bleibt verbunden, wohin es auch reist. Compliance ist eingebaut. SEPA-Lastschrift wie gewohnt. KI-Empfehlungen funktionieren tatsächlich.

### France (Paris) — FR

> **SportLegion est conçu pour le membre qui s'entraîne dans trois pays** — votre membre reste connecté, où qu'il voyage. Le RGPD est intégré. Le prélèvement automatique fonctionne nativement. L'assistant IA est réellement utile.

### Italy (Rome) — IT

> **SportLegion è costruito per il socio che si allena in tre paesi** — il vostro socio resta connesso, ovunque viaggi. GDPR integrato. SDD nativo per gli abbonamenti ricorrenti. L'assistente IA funziona davvero, anche per Bocce e Pallavolo.

## See also

- [channel-matrix.md](channel-matrix.md) — EU-specific channels
- [pricing-strategy.md](pricing-strategy.md) — EU pricing in EUR / GBP
- [brand-guidelines.md](brand-guidelines.md) — EU voice per language
