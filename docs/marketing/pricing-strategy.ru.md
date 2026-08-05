# Pricing strategy

**Язык:** [English](pricing-strategy.md) · Русский

## Pricing philosophy

SportLegion — это **B2B2C SaaS** с двумя pricing surfaces:

1. **Operator subscription** — что tenant gym/studio operators платят нам ежемесячно per location + per active member
2. **End-member pricing** — что end members платят operator (мы это не set; мы предоставляем tools для управления)

Этот документ покрывает (1). Operator-side pricing для end members operator-controlled per their business model.

## Per-region tier strategy

### US (USD)

| Tier | Monthly | Annual prepay | Per-member-active | Notes |
|---|---|---|---|---|
| Starter | $99 | $990 (-17%) | $0.50 | Single location, ≤200 members |
| Growth | $299 | $2,990 | $0.40 | Up to 5 locations, ≤2000 members |
| Scale | $799 | $7,990 | $0.30 | Up to 25 locations, unlimited members |
| Enterprise | Custom | Custom | Custom | 25+ locations, dedicated success manager |

Annual prepay discount permitted (RBI ₹15k cap concern не применим в US).

### EU (EUR) — покрывает Paris / Berlin / Rome launch tenants

| Tier | Monthly | Annual prepay | Per-member-active | Notes |
|---|---|---|---|---|
| Starter | €89 | €890 (-17%) | €0.45 | Single location, ≤200 members; VAT-inclusive |
| Growth | €269 | €2,690 | €0.36 | Up to 5 locations, ≤2000 members |
| Scale | €699 | €6,990 | €0.27 | Up to 25 locations, unlimited members |
| Enterprise | Custom | Custom | Custom | 25+ locations |

**EU-specific notes**:

- **VAT-inclusive display** по [ADR-0108](../adr/0108-per-region-pricing-policy.md). VAT rates различаются per launch country: **France 20%**, **Germany 19%**, **Italy 22%** — displayed price uniform в EUR, VAT line на invoice отражает country of registration оператора.
- **14-day cooling-off period** uniform по EU per consumer-protection rules.
- **Payment methods**: Stripe Subscriptions с **SEPA Direct Debit включённым по всем трём EU launch locations** по [ADR-0068](../adr/0068-subscription-billing.md). Per-location default: SEPA-default в Berlin (Lastschrift cultural norm), cards-default с SEPA co-equal в Paris (prélèvement automatique) и Rome (SDD/RID). Operator-side B2B invoicing follows local invoicing conventions (Pflichtangaben в DE, mention obligatoires во FR, fattura requirements в IT).
- **Cost advantage SEPA**: 0.1-0.3% fee vs 1-3% для cards — meaningfully меняет margin на Growth+ tier; Berlin tenants benefit больше всех.

### UK (GBP)

[ADR-0108](../adr/0108-per-region-pricing-policy.md) требует GBP для UK-резидентов, а `en-GB` — Tier-1 локаль ([ADR-0116](../adr/0116-i18n-architecture.md)), поэтому обслуживать UK из EUR-таблицы нельзя.

| Tier | Monthly | Annual prepay | Per-member-active | Notes |
|---|---|---|---|---|
| Starter | £79 | £790 (-17%) | £0.39 | Single location, ≤200 members; VAT-inclusive |
| Growth | £239 | £2,390 | £0.31 | Up to 5 locations, ≤2000 members |
| Scale | £619 | £6,190 | £0.23 | Up to 25 locations, unlimited members |
| Enterprise | Custom | Custom | Custom | 25+ locations |

**UK-specific notes**:

- **VAT-inclusive display на 20%**, та же конвенция, что и в EUR-таблице.
- **SEPA нет.** UK вышла из удобства прямого дебета единой евро-зоны для GBP; эквивалентный рельс — Bacs Direct Debit, со своим сроком выхода мандата. По умолчанию карты, Bacs предлагается с Growth+, где маржа оправдывает настройку.
- **Это не launch-география.** Тарифы существуют, чтобы на британский запрос был ответ в его валюте, а не потому, что UK-запуск запланирован. Числа привязаны к EUR-таблице по текущему курсу и первыми подлежат пересчёту, если UK станет реальным направлением.

### IN (INR) — самый distinctive

| Tier | Monthly | Quarterly | Annual (one-time charge) | Per-member-active | Notes |
|---|---|---|---|---|---|
| Starter | ₹2,499 | ₹6,999 | ₹24,999 (one-time) | ₹15 | Single location, ≤500 members; GST-inclusive |
| Growth | ₹7,999 | ₹22,999 | ₹89,999 (one-time) | ₹12 | Up to 5 locations, ≤3000 members |
| Scale | ₹14,999 | (n/a — quarterly only above) | (n/a) | ₹9 | Up to 25 locations; **note: ₹14,999 just under RBI ₹15k cap, deliberate** |
| Enterprise | Custom | Custom | Custom | Custom | 25+ locations |

Critical India-specific design points:

- **Scale tier monthly = ₹14,999** — deliberately под ₹15,000 RBI AFA cap по [ADR-0093](../adr/0093-india-payment-providers.md), so silent UPI AutoPay debits work без per-charge OTP
- **Нет auto-renewing annual subscription выше cap** — annual это **one-time charge** для 12-month service term, не recurring auto-debit
- **Quarterly это sweet-spot tier** культурно в India (Cult.fit pattern); featured prominently
- **Growth и Scale в квартальном режиме сознательно пробивают AFA-кап.** ₹22,999 выше ₹15,000, поэтому каждое квартальное списание на этом тарифе идёт с OTP-шагом, а не проходит молча ([ADR-0093](../adr/0093-india-payment-providers.md) §AFA threshold). Альтернатива — увести квартальный тариф под ₹15,000 — поставила бы квартал ниже, чем месяц×3, а это не скидка, а ошибка ценообразования. Четыре аутентифицированных списания в год — принятая цена; месячные тарифы держатся под капом именно затем, чтобы беспроблемный путь оставался доступен тем, кому он нужен
- **Пер-мемберские сборы падают в то же списание.** Growth на ₹7,999 плюс ₹12 × 3,000 участников — это ₹43,999 одним чарджем, выше капа при любом периоде биллинга. AFA применяется к списанию, а не к базовому тарифу, так что любой аккаунт с заметным объёмом участников аутентифицирует каждый чардж
- **GST-inclusive display** по [ADR-0102](../adr/0102-gst-oidar-compliance-india.md); operator видит all-in price
- **18% IGST** added к Enterprise custom pricing на invoice

## Pricing dimensions explained

### Per-location

Reflects operator's deployment scale. Adding location — clear discrete step и в operator's business и в platform's service-delivery cost.

### Per-active-member

Member "active" если has ≥1 booking в trailing 30 days. Inactive members не count toward cap. Это aligns price с platform's actual usage cost (compute, storage, AI inference, notification delivery).

### Why both axes

5-location chain с 200 members использует different infrastructure чем 1-location boutique с 5000 members. Single-axis pricing (per-location only или per-member only) misaligns с cost.

### Annual discount calibration

~17% off annual = ~2 months free. Industry-standard для SaaS; signals commitment без being aggressive.

## Free trial

Standard 14-day free trial across all regions. Operator submits payment method at trial start (не pay-then-trial); auto-converts at trial end unless cancelled.

Для India: trial-end conversion respects ₹15k cap; same monthly tier as during trial unless operator explicitly upgrades.

## Add-ons (cross-region, in-product)

| Add-on | Price | Notes |
|---|---|---|
| Premium AI assistant (Sarvam tier IN, larger model US/EU) | +20% on tier | Extra AI inference allowance |
| Advanced analytics (additional warehouse marts, custom reports) | +$50/mo (или local equivalent) | Tier 2 dashboards |
| Multi-currency settlement | $99/mo | Для operators serving global members |
| White-label web frontend | $200/mo | Custom domain, branding |
| Dedicated CSM | $500/mo | Scale+ tiers only |

## Discounts and promotions

- **Referral**: operator-referred operator gets 1 month free; referrer gets 1 month free
- **Annual prepay**: ~17% as documented above
- **Multi-tenant family**: parent organisation (e.g. franchise group) с N franchisees gets stepped discount per franchisee
- **Pilot pricing**: first 10 operators per region pay 50% for 6 months in exchange для case-study collaboration
- **Industry partnerships**: discount для members of partner industry associations (IHRSA, EuropeActive, etc.)

## Pricing change discipline

- Pricing changes require approval от product + finance + legal
- Existing operators grandfathered for 12 months на price increases (по [ADR-0108](../adr/0108-per-region-pricing-policy.md) framework)
- Pricing tier deletion requires 90-day notice
- Per-region pricing reviewed quarterly against competitor pricing + own unit economics

## Pricing display rules

- **Always show local currency** based на operator's billing region
- **Always show all-in price** (tax-inclusive where regulator-required: VAT в EU, GST в IN)
- **Always show monthly equivalent** когда annual is highlighted (transparency)
- **Never use deceptive "from $X" pricing** — show real tier ladder

## См. также

- [ADR-0009: Pricing model](../adr/0009-pricing-model.md)
- [ADR-0063: Visit and membership pricing](../adr/0063-visit-and-membership-pricing.md)
- [ADR-0068: Subscription billing](../adr/0068-subscription-billing.md)
- [ADR-0093: India payment providers + UPI AutoPay + RBI ₹15k cap](../adr/0093-india-payment-providers.md)
- [ADR-0102: GST/OIDAR compliance for India](../adr/0102-gst-oidar-compliance-india.md)
- [ADR-0108: Per-region pricing policy framework](../adr/0108-per-region-pricing-policy.md)
- [channel-matrix.ru.md](channel-matrix.ru.md) — pricing-page channel placement
- [gtm-playbook-us.ru.md](gtm-playbook-us.ru.md) / [eu](gtm-playbook-eu.ru.md) / [in](gtm-playbook-in.ru.md) — pricing positioning per region
