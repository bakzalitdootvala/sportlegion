# Channel matrix — per-region channel allocation

> Какие каналы используем для каких типов сообщений в каждом регионе. Это практический lookup для маркетологов и инженеров при решении как доставлять конкретное сообщение.

**Язык:** [English](channel-matrix.md) · Русский

## Reading guide

- **Acquisition** = pre-signup сообщения (paid ads, organic SEO, content). Цель: привести prospect к signup.
- **Activation** = post-signup до первого booking. Цель: complete first booking за 7 дней.
- **Engagement** = active user, regular bookings. Цель: maintain frequency.
- **Reactivation** = пользователь inactive >14 дней. Цель: re-trigger booking.
- **Retention** = paid subscribers. Цель: prevent churn.
- **Win-back** = cancelled / lapsed users. Цель: restore.
- **Transactional** = booking confirmation, payment receipt, OTP, password reset (не marketing class — для completeness).

## US channel matrix

| Phase | Primary | Secondary | Fallback | Notes |
|---|---|---|---|---|
| Acquisition | Google Ads, Facebook Ads, TikTok | SEO content, podcast sponsorships | Influencer partnerships | iOS share ~50%, plan под Apple ATT |
| Activation | Email, push (FCM/APNs) | SMS via Twilio | In-app modal | Email opens 25% baseline; push opens 10-15% |
| Engagement | Push (FCM/APNs) | Email | WhatsApp (где opted-in) | Большинство US users не настраивает WhatsApp для businesses |
| Reactivation | Email | Push, SMS | Direct phone | Tiered intensity: 14d email, 30d email + push, 60d cold-call segment |
| Retention | Email (newsletter), in-app | Push (sparingly) | — | Frequency cap: 2 marketing emails/неделя |
| Win-back | Email + discount offer | SMS | — | Single send + 7d follow-up; если no engagement, mark as cold |
| Transactional | Email, push | SMS (OTP, payment failure) | Voice IVR (OTP fallback редкий в US) | High deliverability; FCM/APNs reliable |

## EU channel matrix (covers Paris / Berlin / Rome launch tenants)

| Phase | Primary | Secondary | Fallback | Notes |
|---|---|---|---|---|
| Acquisition | Google Ads, organic SEO, content marketing | Facebook/Instagram, **WhatsApp Business** (DE/IT) | LinkedIn (B2B operator side) | GDPR consent на opt-in; per-country language creative (FR / DE / IT) |
| Activation | Email, push (FCM/APNs) | SMS (cost-sensitive); **WhatsApp utility templates** в DE/IT | In-app modal | Строгий opt-in flow, построенный под требования GDPR к согласию |
| Engagement | Push, email | **WhatsApp Business** (доминирует в IT, растёт в DE; lower share во FR где Messenger leads) | Telegram (русскоязычная диаспора opt-in по всем трём) | Per-country: WhatsApp default для IT/DE consumers, email-first для FR |
| Reactivation | Email + push | WhatsApp где opted-in | — | GDPR right-to-object respected |
| Retention | Email newsletter, in-app | Push (sparingly), WhatsApp marketing template (DE/IT) | — | Frequency cap: 2 marketing emails/неделя |
| Win-back | Email + CRD withdrawal-window awareness | WhatsApp template (24h до win-back deadline) | — | Single send only; respect "do not contact" robustly |
| Transactional | Email, push | SMS (OTP, payment failure), WhatsApp utility (DE/IT) | — | FCM/APNs reliable; iOS share ~30% |

**Per-country messenger preference внутри EU**:

- **Paris (FR)**: Email + Push primary; Facebook Messenger > WhatsApp; SMS для OTP-class
- **Berlin (DE)**: WhatsApp Business — dominant consumer messenger; Email/push co-equal; Telegram для русскоязычной диаспоры opt-in
- **Rome (IT)**: WhatsApp Business overwhelmingly dominant (Italian consumer-messenger landscape WhatsApp-centric); Telegram для диаспоры и tech-сегмента

**Payment-method messaging в checkout copy** (по [ADR-0068](../adr/0068-subscription-billing.md)):

- Berlin: "**SEPA-Lastschrift** (empfohlen) oder Kartenzahlung"
- Paris: "**Carte bancaire** (par défaut) ou **prélèvement automatique** (SEPA)"
- Rome: "**Carta di credito** (predefinito) o **SDD** (addebito diretto SEPA)"

## IN channel matrix (самый дифференцированный)

| Phase | Primary | Secondary | Fallback | Notes |
|---|---|---|---|---|
| Acquisition | Google Ads (Hindi + English), Instagram, YouTube | Facebook, content marketing | Influencer (fitness creators) | Гнать Hindi- и English-креатив сплитом с первого дня — что победит, это измерение, а не допущение |
| Activation | **WhatsApp utility template** (booking-CTA), push | Email, SMS | In-app modal | WhatsApp dominates; email weak |
| Engagement | **WhatsApp** (free inside CSW) | Push (с OEM caveat по [ADR-0096](../adr/0096-push-notification-fallback.md)) | SMS | WhatsApp Service messages free inside 24h CSW = огромный cost saver |
| Reactivation | WhatsApp utility template | SMS (с DLT) | Email | Email имеет low engagement в IN |
| Retention | WhatsApp marketing template | Push | — | Marketing WhatsApp ~$0.011/msg India, frequency-cap aware |
| Win-back | WhatsApp marketing + offer | SMS | — | Hindi copy если user prefers Hindi |
| Transactional | Push → WhatsApp utility (CSW) → SMS via MSG91 → Voice IVR via Exotel | — | — | Полная chain по [ADR-0096](../adr/0096-push-notification-fallback.md) для OTP class |

## Key per-region differences

### iOS / Android split

- US: ~50/50 — APNs и FCM matter equally
- EU: ~70/30 Android/iOS — FCM weighted, APNs важно для premium-skewed apps
- IN: ~95/5 Android/iOS — APNs essentially negligible; OEM push fallback critical (Xiaomi/OPPO/Vivo/Realme killing FCM в background)

### Email open rates (industry baselines)

- US: ~25% open rate
- EU: ~28% (немного выше; less email saturation)
- IN: ~12% (email weak vs WhatsApp; зарезервирован для specific use cases)

### WhatsApp role

- US: opt-in, low overall adoption для businesses
- EU: variable (DE/FR growing, UK/NL slower)
- IN: **dominant** — primary conversational channel; first-class throughout the matrix

### SMS role

- US: secondary, mostly transactional (carrier short-codes работают fine)
- EU: secondary, GDPR-aware (consent-mandatory)
- IN: secondary, **TRAI DLT compliance mandatory** по [ADR-0095](../adr/0095-trai-dlt-sms-msg91.md); MSG91 как IN-native provider

### Voice / IVR

- US: rare; зарезервирован для high-value confirmations
- EU: rare
- IN: **OTP fallback channel** по [ADR-0105](../adr/0105-voice-ivr-exotel-fallback.md); Exotel-driven; Hindi TTS где user prefers

### Quiet hours

Все регионы: 22:00 - 08:00 user-local time по [ADR-0104](../adr/0104-timezone-handling-invariant.md). Critical/transactional bypass; marketing/lifecycle defer до next acceptable window.

## Frequency caps

Default per-user marketing-class limits per period:

- US/EU: max 3 marketing messages per user per week
- IN: max 4 per week (WhatsApp может absorb больше без fatigue)

Per-tenant override allowed; per-user opt-out always honoured immediately.

## См. также

- [ADR-0094: WhatsApp Business API via BSP](../adr/0094-whatsapp-business-api-bsp.md)
- [ADR-0095: TRAI DLT for SMS](../adr/0095-trai-dlt-sms-msg91.md)
- [ADR-0096: Push notification fallback](../adr/0096-push-notification-fallback.md)
- [ADR-0105: Voice/IVR via Exotel](../adr/0105-voice-ivr-exotel-fallback.md)
- [ADR-0107: Marketing service bounded context](../adr/0107-marketing-service-bounded-context.md)
- [lifecycle-map.ru.md](lifecycle-map.ru.md) — полный lifecycle sequencing
