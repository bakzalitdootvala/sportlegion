# Channel matrix — per-region channel allocation

> Which channels we use for which message types in each region. This is the practical lookup table for marketers and engineers when deciding how a given communication should be delivered.

**Language:** English · [Русский](channel-matrix.ru.md)

## Reading guide

- **Acquisition** = pre-signup messages (paid ads, organic SEO, content). Goal: get prospect to sign up.
- **Activation** = post-signup before first booking. Goal: complete first booking within 7 days.
- **Engagement** = active user, regular bookings. Goal: maintain frequency.
- **Reactivation** = user inactive >14 days. Goal: re-trigger booking.
- **Retention** = paid subscribers. Goal: prevent churn.
- **Win-back** = cancelled / lapsed users. Goal: restore.
- **Transactional** = booking confirmation, payment receipt, OTP, password reset (not marketing class — included for completeness).

## US channel matrix

| Phase | Primary | Secondary | Fallback | Notes |
|---|---|---|---|---|
| Acquisition | Google Ads, Facebook Ads, TikTok | SEO content, podcast sponsorships | Influencer partnerships | iOS share ~50%, plan for Apple ATT |
| Activation | Email, push (FCM/APNs) | SMS via Twilio | In-app modal | Email opens 25% baseline; push opens 10-15% |
| Engagement | Push (FCM/APNs) | Email | WhatsApp (where opted-in) | Most US users do not have WhatsApp set up for businesses |
| Reactivation | Email | Push, SMS | Direct phone | Tiered intensity: 14d email, 30d email + push, 60d cold-call segment |
| Retention | Email (newsletter), in-app | Push (sparingly) | — | Frequency cap: 2 marketing emails/week |
| Win-back | Email + discount offer | SMS | — | Single send + 7d follow-up; if no engagement, mark as cold |
| Transactional | Email, push | SMS (OTP, payment failure) | Voice IVR (OTP fallback rare in US) | High deliverability; FCM/APNs reliable |

## EU channel matrix (covers Paris / Berlin / Rome launch tenants)

| Phase | Primary | Secondary | Fallback | Notes |
|---|---|---|---|---|
| Acquisition | Google Ads, organic SEO, content marketing | Facebook/Instagram, **WhatsApp Business** (DE/IT) | LinkedIn (B2B operator side) | GDPR consent on opt-in; per-country language creative (FR / DE / IT) |
| Activation | Email, push (FCM/APNs) | SMS (cost-sensitive); **WhatsApp utility templates** in DE/IT | In-app modal | Strict opt-in flow built to GDPR consent requirements |
| Engagement | Push, email | **WhatsApp Business** (dominant in IT, growing in DE; lower share in FR where Messenger leads) | Telegram (Russian-speaking diaspora opt-in across all three) | Per-country: WhatsApp default for IT/DE consumers, email-first for FR |
| Reactivation | Email + push | WhatsApp where opted-in | — | GDPR right-to-object respected |
| Retention | Email newsletter, in-app | Push (sparingly), WhatsApp marketing template (DE/IT) | — | Frequency cap: 2 marketing emails/week |
| Win-back | Email + CRD withdrawal-window awareness | WhatsApp template (24h before win-back deadline) | — | Single send only; respect "do not contact" robustly |
| Transactional | Email, push | SMS (OTP, payment failure), WhatsApp utility (DE/IT) | — | FCM/APNs reliable; iOS share ~30% |

**Per-country messenger preference inside EU**:

- **Paris (FR)**: Email + Push are primary; Facebook Messenger > WhatsApp; SMS for OTP-class
- **Berlin (DE)**: WhatsApp Business is the dominant consumer messenger; Email/push co-equal; Telegram for Russian-speaking diaspora opt-in
- **Rome (IT)**: WhatsApp Business is overwhelmingly dominant (Italian consumer-messenger landscape is WhatsApp-centric); Telegram for diaspora and tech-segment

**Payment-method messaging in checkout copy** (per [ADR-0068](../adr/0068-subscription-billing.md)):

- Berlin: "**SEPA-Lastschrift** (empfohlen) oder Kartenzahlung"
- Paris: "**Carte bancaire** (par défaut) ou **prélèvement automatique** (SEPA)"
- Rome: "**Carta di credito** (predefinito) o **SDD** (addebito diretto SEPA)"

## IN channel matrix (the most differentiated)

| Phase | Primary | Secondary | Fallback | Notes |
|---|---|---|---|---|
| Acquisition | Google Ads (Hindi + English), Instagram, YouTube | Facebook, content marketing | Influencer (fitness creators) | Run Hindi and English creative as a split from day one — which wins is a measurement, not an assumption |
| Activation | **WhatsApp utility template** (booking-CTA), push | Email, SMS | In-app modal | WhatsApp dominates; email weak |
| Engagement | **WhatsApp** (free inside CSW) | Push (with OEM caveat per [ADR-0096](../adr/0096-push-notification-fallback.md)) | SMS | WhatsApp Service messages free inside 24h CSW = huge cost saver |
| Reactivation | WhatsApp utility template | SMS (with DLT) | Email | Email has low engagement in IN |
| Retention | WhatsApp marketing template | Push | — | Marketing WhatsApp ~$0.011/msg India, frequency-cap aware |
| Win-back | WhatsApp marketing + offer | SMS | — | Hindi copy if user prefers Hindi |
| Transactional | Push → WhatsApp utility (CSW) → SMS via MSG91 → Voice IVR via Exotel | — | — | Full chain per [ADR-0096](../adr/0096-push-notification-fallback.md) for OTP class |

## Key per-region differences

### iOS / Android split

- US: ~50/50 — both APNs and FCM matter equally
- EU: ~70/30 Android/iOS — FCM weighted, APNs important for premium-skewed apps
- IN: ~95/5 Android/iOS — APNs essentially negligible; OEM push fallback critical (Xiaomi/OPPO/Vivo/Realme killing FCM in background)

### Email open rates (industry baselines)

- US: ~25% open rate
- EU: ~28% (slightly higher; less email saturation)
- IN: ~12% (email is weak vs WhatsApp; reserved for specific use cases)

### WhatsApp role

- US: opt-in, low overall adoption for businesses
- EU: variable (DE/FR growing, UK/NL slower)
- IN: **dominant** — primary conversational channel; first-class throughout the matrix

### SMS role

- US: secondary, mostly transactional (carrier short-codes work fine)
- EU: secondary, GDPR-aware (consent-mandatory)
- IN: secondary, **TRAI DLT compliance mandatory** per [ADR-0095](../adr/0095-trai-dlt-sms-msg91.md); MSG91 as IN-native provider

### Voice / IVR

- US: rare; reserved for high-value confirmations
- EU: rare
- IN: **OTP fallback channel** per [ADR-0105](../adr/0105-voice-ivr-exotel-fallback.md); Exotel-driven; Hindi TTS where user prefers

### Quiet hours

All regions: 22:00 - 08:00 user-local time per [ADR-0104](../adr/0104-timezone-handling-invariant.md). Critical/transactional bypass; marketing/lifecycle defer to next acceptable window.

## Frequency caps

Default per-user marketing-class limits per period:

- US/EU: max 3 marketing messages per user per week
- IN: max 4 per week (WhatsApp can absorb more without fatigue)

Per-tenant override allowed; per-user opt-out always honoured immediately.

## See also

- [ADR-0094: WhatsApp Business API via BSP](../adr/0094-whatsapp-business-api-bsp.md)
- [ADR-0095: TRAI DLT for SMS](../adr/0095-trai-dlt-sms-msg91.md)
- [ADR-0096: Push notification fallback](../adr/0096-push-notification-fallback.md)
- [ADR-0105: Voice/IVR via Exotel](../adr/0105-voice-ivr-exotel-fallback.md)
- [ADR-0107: Marketing service bounded context](../adr/0107-marketing-service-bounded-context.md)
- [lifecycle-map.md](lifecycle-map.md) — full lifecycle sequencing
