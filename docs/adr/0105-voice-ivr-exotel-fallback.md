# 0105. Voice / IVR fallback channel via Exotel

- **Status:** Proposed
- **Date:** 2026-05-13
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-13 — Proposed (design pass for India region; adds voice as a fallback channel for OTP-class messages, addressing the well-documented Indian SMS-delivery edge cases).

## Context

In India, SMS delivery (per [ADR-0095](0095-trai-dlt-sms-msg91.md)) is generally reliable through MSG91 with proper DLT registration, but edge cases persist:

- **Carrier-level filtering** can drop SMS even from registered DLT senders (rate-throttling, sender-reputation degradation, transient operator issues)
- **DND (Do-Not-Disturb) registry** — users on DND cannot receive promotional SMS at all; transactional/OTP exempted but enforcement varies by carrier
- **Roaming users** sometimes don't receive SMS reliably
- **Network outages** at user level

For OTP-class messages (login, password reset, payment confirmation, AFA for recurring billing per [ADR-0093](0093-india-payment-providers.md)), failed delivery breaks the user flow critically. The fallback chain in [ADR-0096](0096-push-notification-fallback.md) lists voice IVR as the last-resort escalation for OTP class. This ADR concretises that.

In the Indian market, **voice IVR for OTP fallback is a recognised pattern** — banks, fintechs, ride-hailing all use it. The user gets a phone call from an automated system that reads the OTP digit-by-digit ("Your code is six four two three nine"). The pattern is operationally proven and culturally accepted.

The provider question:

- **Exotel** is the de facto Indian voice/IVR CPaaS leader. Strong API, good multilingual TTS (Hindi + English + several Indic), competitive pricing, deep telecom integration, established brand
- **Knowlarity** — older competitor, more enterprise-oriented; weaker DX
- **Ozonetel** — solid; less mindshare
- **Twilio** — global reach but India voice pricing not competitive; less locally-aware
- **MyOperator** — small business focus; not a fit

## Decision

**Exotel is integrated as a voice/IVR provider in `sportlegion_notifications` for OTP-class fallback delivery. Activation: when push fails AND SMS fails for an OTP-class message, voice IVR is triggered as last-resort.**

### Architectural placement

Exotel sits in `sportlegion_notifications` as a `VoiceTransport`:

```
sportlegion_notifications/
├── transports/
│   ├── push/
│   ├── sms/
│   ├── whatsapp/
│   ├── email/
│   └── voice/
│       ├── exotel_transport.py        # IN-routed voice
│       └── twilio_voice_transport.py  # non-IN voice (deferred)
```

Routing: voice for IN destinations goes through Exotel; voice for non-IN (if/when added) goes through Twilio Voice.

### Trigger conditions

Voice IVR is **only** triggered for OTP-class messages, **only** when both push and SMS have failed (per fallback chain in [ADR-0096](0096-push-notification-fallback.md)):

- T+0: original send (push/email)
- T+30s: no ack → SMS fallback
- T+60s: no SMS delivery report or behavioural confirmation → voice IVR

### Voice flow

The voice call:

1. Exotel places call to user's registered phone number (E.164 format with `+91` prefix)
2. User picks up; TTS greeting in user's preferred language: "Hello. SportLegion here with your verification code."
3. TTS reads OTP digit-by-digit, slowly: "Your code is six. Four. Two. Three. Nine."
4. TTS repeats once: "Once more. Six. Four. Two. Three. Nine."
5. TTS closes: "If you did not request this code, please contact support. Goodbye."
6. Call disconnects

Total call duration: ~25-35 seconds. Cost ~₹2-5 per call (USD ~$0.025-0.06).

### Multilingual TTS

Exotel supports Hindi and English natively for TTS. Per user's profile language preference:

- English (en-IN): English TTS voice
- Hindi (hi-IN): Hindi TTS voice (Devanagari pronunciation)
- Other Indic languages: deferred (Sarvam STT/TTS per [ADR-0101](0101-multi-region-llm-routing-sarvam.md) is an alternative for Tamil/Telugu/Kannada/etc., integrating via Sarvam audio API; routed through Exotel as voice carrier)

Number digits are spoken individually in the user's language: "छह, चार, दो, तीन, नौ" for Hindi.

### Webhook handling

Exotel webhooks notify the platform of:

- `call.answered` — user picked up; OTP delivered
- `call.no_answer` — call rang out without pickup
- `call.failed` — connection error
- `call.busy` — user line busy

OTP-class fallback escalation considers `call.answered` as successful delivery; `no_answer`/`failed`/`busy` as final failure (no further escalation).

### Rate limits and abuse prevention

- **Per-user rate limit**: max 3 voice IVR calls per user per hour (prevent abuse if push/SMS fallbacks are stuck in a loop)
- **Per-tenant cost cap**: configurable monthly cap on voice IVR spend (prevent runaway costs from a misconfigured fallback)
- **Time-of-day restrictions**: no IVR calls between 22:00 and 08:00 user-local time per [ADR-0104](0104-timezone-handling-invariant.md) timezone awareness — UNLESS the user has opted into out-of-hours OTP for time-sensitive transactions
- **Anti-spoofing**: caller ID consistently shows tenant's verified phone number; user can verify by calling back

### What's *not* in scope

- **Inbound IVR** (user calls platform for support) — out of scope; support is handled via in-app chat / WhatsApp / email
- **Voice OTP as primary** (instead of SMS-primary) — not adopted; voice is fallback, not first choice (cost + latency)
- **Voice for non-OTP messages** (e.g. booking confirmation read aloud) — out of scope; channel is reserved for OTP fallback
- **Voice biometrics / voice auth** — out of scope

### Cost economics

Per-message economics across the fallback chain (IN destinations):

- Push (FCM): free
- WhatsApp utility (inside CSW): free
- WhatsApp utility (outside CSW): ~$0.003
- SMS via MSG91: ~$0.002
- Voice IVR via Exotel: ~$0.025-0.06

Voice IVR is the most expensive per-event, but triggered rarely (estimate: ~1-3% of OTP-class messages reach the voice escalation). Monthly cost impact small absolute; reliability gain on critical OTP flow large.

### Provider configuration

Exotel credentials per `secret/sportlegion/notifications/exotel/credentials` in Vault per [ADR-0077](0077-secrets-management-vault.md). Single platform-wide Exotel account (vs per-tenant); Exotel's own multi-tenant routing labels calls per `sub_account_id` for billing attribution.

### Observability

- `voice_call_attempts_total{tenant,language,status}`
- `voice_call_duration_seconds{tenant,status}`
- `voice_call_cost_inr_total{tenant}`
- `otp_voice_escalation_total{tenant,outcome}` — tracks how often the voice escalation is triggered and its outcome

## Consequences

**Easier:**

- **OTP delivery reliability approaches 99.9%+** for the chain push → SMS → voice. Critical user flows (login, payment) become essentially never-blocked-by-channel-failure.
- **Native Indian-market expectation met** — voice OTP is normal; users aren't surprised when it happens.
- **Multilingual support** — Hindi voice OTP serves a large Indian user demographic that prefers Hindi communication.
- **Defensible compliance posture** — for time-sensitive auth flows (payment AFA), demonstrating multi-channel delivery effort matters in audit.

**Harder:**

- **Additional vendor integration** — Exotel SDK, webhook handling, error modes, reconciliation. Not trivial but well-defined.
- **Cost per voice event ~10-20× the cost of a SMS** — bounded by rate limits and triggered rarely, but a real line item.
- **Voice quality variability** — some carriers/regions have poor voice quality; OTP digit clarity at risk; mitigated by repeating and slow speech.
- **Time-of-day constraints** — late-night OTP delivery sometimes blocked by quiet-hours; user-experience trade-off.

## Alternatives considered

### Skip voice IVR; accept higher OTP failure rate

Decision rejected — Indian SMS edge cases are real and persistent; the cost of voice fallback is moderate and the reliability gain is significant for the most critical user flows.

### Twilio Voice for India

Decision rejected — Twilio's India voice pricing is uncompetitive; the local provider path is better operationally and economically.

### WhatsApp call (voice over WhatsApp)

Decision rejected — Meta does not currently offer programmatic voice-call API for businesses; only person-to-person voice. Plus Hindi TTS quality on Meta side is unproven.

### Custom-voice solution (record human voice, play back digits)

Decision rejected — Exotel's TTS is good enough; building custom voice infrastructure is undifferentiated heavy lifting.

### Exotel for everything (replace MSG91 for SMS too)

Decision rejected — Exotel's SMS surface is secondary to its voice business; MSG91 is the better SMS provider per [ADR-0095](0095-trai-dlt-sms-msg91.md). Multi-vendor specialisation (each best-in-class for its channel) is the right architecture.

## See also

- [ADR-0006](0006-fail-open-for-auxiliary-systems.md) — fallback philosophy
- [ADR-0008](0008-timing-and-ttl-constants.md) — fallback timing constants
- [ADR-0034](0034-feature-flags-progressive-delivery.md) — feature flags including `voice_ivr_otp_fallback_enabled`
- [ADR-0077](0077-secrets-management-vault.md) — Vault path for Exotel credentials
- [ADR-0093](0093-india-payment-providers.md) — RBI AFA requirements that drive OTP-class messages
- [ADR-0094](0094-whatsapp-business-api-bsp.md) — WhatsApp utility template fallback (precedes voice in chain)
- [ADR-0095](0095-trai-dlt-sms-msg91.md) — SMS via MSG91 (precedes voice in chain)
- [ADR-0096](0096-push-notification-fallback.md) — fallback chain that culminates in voice for OTP class
- [ADR-0101](0101-multi-region-llm-routing-sarvam.md) — Sarvam STT/TTS for additional Indic voice languages
- [ADR-0104](0104-timezone-handling-invariant.md) — quiet-hours awareness in user-local timezone
