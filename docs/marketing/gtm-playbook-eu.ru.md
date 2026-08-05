# GTM playbook — European Union

**Язык:** [English](gtm-playbook-eu.md) · Русский

## Positioning для EU tenants

**Primary message**: "Privacy-by-design fitness platform, построенная под EU data residency и права субъектов данных, с international member portability — европейский выбор для operators с cross-border members."

**Differentiator vs Glofox / Mindbody EU**: оба — состоявшиеся продукты с реальными клиентами; разница, на которую мы претендуем, в охвате, а не в качестве. Ни один из них не построен вокруг участника, который за год тренируется в трёх странах, — а это тот случай, под который спроектирован SportLegion. SportLegion позиционируется как **European-built compliance discipline meeting global member reach**.

## ICP (Ideal Customer Profile)

- **Primary (launch tenants)**: independent fitness chains в наших трёх launch-городах — **Париж (FR)**, **Берлин (DE)**, **Рим (IT)** — 3-30 locations each
- **Secondary**: yoga / pilates / boutique fitness studio chains по DACH (DE/AT/CH), France, Italy, UK, Netherlands, Spain
- **Tertiary**: padel / squash / racquet sport clubs (padel boom в ES/FR/IT)

## Value proposition pillars

1. **GDPR-by-design** — data subject rights endpoints, consent management, DPA-ready breach response (по [ADR-0099](../adr/0099-multi-jurisdiction-breach-response.md))
2. **EU data residency** — primary cluster в EU, member data stays в EU by default по [ADR-0087](../adr/0087-multi-region-data-residency.md)
3. **"Find your sport, anywhere"** — German moving в Бангалор для work находит ваш handball-style equivalent; Frenchman в NYC находит petanque; Italian relocating в LA находит bocce community
4. **Multi-language native** — EN / FR / DE / IT / ES first-class (HI для IN tenants, RU для diaspora opt-in); locale-correct from signup
5. **Glofox-class core operator UX** — slot booking, class management, freeze/pause, referrals
6. **Native EU payment rails** — Stripe + **SEPA Direct Debit** по всем трём EU launch locations (по [ADR-0068](../adr/0068-subscription-billing.md)); `Lastschrift` default в Berlin, `prélèvement automatique` co-equal в Paris, SDD/RID co-equal в Rome — local consumer payment cultures respected
7. **Modern AI assistant** — privacy-respecting (PII redacted at egress по [ADR-0100](../adr/0100-pii-redaction-presidio.md), с EU-specific recognisers для Codice Fiscale, Personalausweis, NIR)

## Pricing positioning

- Per-location monthly subscription in EUR
- VAT-inclusive display per region по [ADR-0108](../adr/0108-per-region-pricing-policy.md)
- Annual subscription option с cooling-off period documented (CRD 2011/83/EU Art. 9)
- 14-day free trial standard

## Channel strategy (acquisition)

- **Google Ads**: per-country, per-language ("logiciel salle de sport" FR, "Fitnessstudio Software" DE, etc.)
- **Industry presence**: FIBO Cologne, EuropeActive
- **Content**: SEO-optimised content per language; blog на GDPR для fitness operators (high-value lead magnet)
- **Direct sales** для chains > 5 locations; channel-partner sales через Glofox-alternatives positioning
- **Partnerships**: EU payment providers (Stripe EU, Adyen, Mollie), wearable EU partner programs

## Compliance obligations

- Privacy-by-design scaffolding, построенный под GDPR по [ADR-0021](../adr/0021-compliance-posture.md) — один regulation, **три supervisory authorities** для нашей launch geography (CNIL во Франции, BfDI/BlnBDI в Германии, Garante Privacy в Италии). Заявляем архитектуру, а не сертификацию: этот ADR — референс того, что можно и чего нельзя говорить вовне
- Per-country DPA breach notification в 72h по [ADR-0099](../adr/0099-multi-jurisdiction-breach-response.md)
- DSA / DMA awareness для content на платформе (out of scope для booking SaaS; informational)
- NIS2 incident reporting где classified по ADR-0099 (DE/FR/IT all transposed; thresholds vary)
- 14-day cooling-off period на subscriptions по consumer-protection rules (uniform по EU)
- VAT registration per country (~€10k threshold типично для cross-border services); rates differ — FR 20%, DE 19%, IT 22%

## Key competitors

- **Glofox**, **Mindbody**, **TeamUp**, **Eversports**, **Bsport**

Однострочных характеристик сознательно нет. Владение, штаб-квартира и ценовая позиция на этом рынке меняются достаточно часто, чтобы написанный сегодня буллет устарел за год, а протухшее утверждение о конкуренте — ровно та ошибка, которую и легко проверить, и стыдно на ней попасться. По [brand-guidelines.ru.md](brand-guidelines.ru.md) мы не глумимся над конкурентами — они существуют, у них есть клиенты, мы выигрываем по существу. Любое сравнительное утверждение, доходящее до живого текста, требует датированного источника в момент написания.

## Differentiator messaging per launch geography

### Germany (Berlin) — DE

> **SportLegion ist für das Mitglied gebaut, das in drei Ländern trainiert** — Ihr Mitglied bleibt verbunden, wohin es auch reist. Compliance ist eingebaut. SEPA-Lastschrift wie gewohnt. KI-Empfehlungen funktionieren tatsächlich.

### France (Paris) — FR

> **SportLegion est conçu pour le membre qui s'entraîne dans trois pays** — votre membre reste connecté, où qu'il voyage. Le RGPD est intégré. Le prélèvement automatique fonctionne nativement. L'assistant IA est réellement utile.

### Italy (Rome) — IT

> **SportLegion è costruito per il socio che si allena in tre paesi** — il vostro socio resta connesso, ovunque viaggi. GDPR integrato. SDD nativo per gli abbonamenti ricorrenti. L'assistente IA funziona davvero, anche per Bocce e Pallavolo.

## См. также

- [channel-matrix.ru.md](channel-matrix.ru.md) — EU-specific channels
- [pricing-strategy.ru.md](pricing-strategy.ru.md) — EU pricing in EUR / GBP
- [brand-guidelines.ru.md](brand-guidelines.ru.md) — EU voice per language
