# 0059. Omnichannel messenger gateway — native adapters with Twilio Conversations as escape hatch

- **Status:** Proposed
- **Date:** 2026-04-24
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-24 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0057](0057-multi-messenger-ingress.md) establishes a unified `MessengerAdapter` Protocol with native adapters for Telegram, WhatsApp Business, LINE, Facebook Messenger, and iMessage Business Chat. Native adapters give us platform-correct UX (Telegram inline keyboards, WhatsApp Business templates, Messenger quick replies, iMessage list pickers) at the cost of one more SDK and one more security surface per platform.

There are scenarios where another native adapter is the *wrong* trade:

- A platform we deliberately did not implement natively ([ADR-0057](0057-multi-messenger-ingress.md) excludes WhatsApp and Viber on operational-cost grounds) becomes commercially required.
- Cross-platform conversation continuity is required ("started a conversation in iMessage on the phone, continuing on the web widget").
- A new market opens with a regional messenger we don't carry natively — LINE for Japan/Taiwan, Zalo for Vietnam, KakaoTalk for Korea. None of these has a native adapter, and per [ADR-0057](0057-multi-messenger-ingress.md) none is planned while the footprint stays EU + US + IN.
- A unified audit trail across channels is a hard compliance requirement.

The industry-standard answer for these cases is an **omnichannel messaging platform** — Twilio Conversations API, Sinch, MessageBird/Bird. They abstract a dozen channels behind one API, at the cost of vendor lock and per-message pricing.

The interesting decision is **not** "Twilio yes/no" — it's the **boundary**: where the native adapters end, where the gateway begins, what data crosses, and how vendor lock is bounded. This ADR fixes that boundary.

## Decision

### Two-tier ingress

1. **Native adapters** for platforms we have committed to: Telegram, WhatsApp Business, Messenger, iMessage. LINE and Viber are explicitly *not* on that list — [ADR-0057](0057-multi-messenger-ingress.md) rejects both as carrying cost without coverage in EU + US + IN, and routes them here if a real commercial need ever appears.
2. **Twilio Conversations API** as the escape hatch for everything else. Single onboarding, multiple channels behind one webhook.

A platform is on the native list iff:
- It is the dominant or near-dominant channel in one of our operating geographies (EU/US/IN), AND
- The platform's native API offers UX we'd lose through a vendor abstraction (rich keyboards, templates, native attachment types), AND
- Operational onboarding cost is one-time-ish (not perpetual approval cycles).

Everything else routes through Twilio Conversations: WhatsApp (if added), SMS/MMS (US-specific), Viber (if added), Webchat widget on the catalogue site, future regional messengers.

### `TwilioGatewayAdapter` — one adapter, many channels

`TwilioGatewayAdapter` implements `MessengerAdapter` ([ADR-0057](0057-multi-messenger-ingress.md)) once. From handler code's perspective, Twilio is a *single platform_id* with a sub-channel discriminator:

```python
class ConversationEvent(BaseModel):
    platform_id: PlatformId            # = "twilio_gateway" for all Twilio-routed traffic
    sub_channel: SubChannel | None     # = "whatsapp" | "sms" | "viber" | "webchat" | ...
    ...
```

Handlers that genuinely need to render differently for SMS (no buttons; degrade to numbered list) inspect `sub_channel`. Most handlers do not — they get back what `ConversationReply.deliverability` told them.

### Twilio webhook ingress

```
POST /v1/hooks/twilio
```

Twilio signs every webhook with `X-Twilio-Signature` (HMAC-SHA1 over URL + sorted params, key = Auth Token). Adapter validates strictly; mismatch → 403 + `bot_webhook_signature_failure_total{platform_id="twilio_gateway"}` increments.

Cloudflare WAF: allowlist Twilio's published Edge Locations IP ranges for `/v1/hooks/twilio`.

Auth Token rotated per [ADR-0038](0038-secrets-rotation-policy.md) on the standard 180-day cadence; Twilio supports two active Auth Tokens during overlap, matching our dual-key rotation pattern.

### Outbound through Twilio

`TwilioGatewayAdapter.send_reply` posts to `https://conversations.twilio.com/v1/Conversations/{ConversationSid}/Messages`. Per-channel restrictions apply at Twilio's side and ours both:

- **WhatsApp via Twilio**: 24h session window + pre-approved templates for outbound outside the window. Adapter honours this; an out-of-session non-template send is rejected before the wire call.
- **SMS**: per-segment cost (160 chars / segment GSM-7, 70 chars UCS-2). Adapter splits and counts segments; cost label propagates to `CostTracker`.
- **Webchat widget**: session-bound; if session closed, message is queued in Twilio for next-open (their semantics).

### Cost model

Per [ADR-0033](0033-cost-model-methodology.md). Twilio billing surfaces:

- **Per-message** — varies by sub-channel (SMS in the US ~$0.0079, WhatsApp template ~$0.005-$0.04 depending on category and country, webchat ~$0.005).
- **Per active conversation per month** — Conversations API has a flat fee per active conversation (≥ 1 message in the month).
- **Phone number rentals** for SMS — fixed cost per number per month.

`CostTracker.record_messenger_cost(provider="twilio", sub_channel, count, usd)` integrates per [ADR-0033](0033-cost-model-methodology.md). Monthly reconciliation against Twilio invoice.

### Vendor-lock containment

We minimise lock-in deliberately:

- **Conversation history is not stored only in Twilio.** Every event we receive is mirrored into `interactions` ([ADR-0011](0011-interaction-log-vs-audit-log.md)) with `provider="twilio_gateway"` + `sub_channel`. Twilio is a transit, not a source of truth.
- **Identity mapping in our DB.** `external_identities` ([ADR-0058](0058-oauth-identity-providers.md)) gets `provider="twilio_<sub_channel>"` rows for cross-channel users.
- **Egress portability.** If we decide to migrate off Twilio (cost, outage tolerance, compliance), we keep our identity + conversation history; we re-build native adapters for the channels Twilio routed for us, OR migrate to Sinch / Bird, OR move that channel's traffic to WhatsApp Business API direct.
- **Fallback matrix.** If Twilio is unavailable, the affected sub-channels degrade per [ADR-0006](0006-fail-open-for-auxiliary-systems.md) — we cannot send outbound on those channels until Twilio recovers; inbound via those channels is queued at Twilio's side. We do not attempt to fail over WhatsApp to "WhatsApp direct" mid-incident; that is a planned migration, not a runtime fallback.

### When to add a channel as native vs. via Twilio

Decision rubric in `docs/messenger-channel-decision.md`:

| Question | Native adapter | Twilio gateway |
| --- | --- | --- |
| Channel is dominant in an operating geography? | Native | Twilio |
| Channel is dominant in an emerging market (12-month horizon)? | Re-evaluate at 12 months | Twilio |
| Channel has rich UX worth preserving (templates, rich cards)? | Native | Twilio |
| Operational onboarding is a one-time cost? | Native | Twilio |
| Operational onboarding is ongoing (template approvals, reviews)? | Twilio | Twilio |
| Per-message cost via Twilio is materially higher than direct? | Native | Twilio (until volume justifies migration) |

A channel can transition. WhatsApp via Twilio today; if volume grows past Twilio's per-message premium break-even, migrate to WhatsApp Business API direct. The native-adapter shape ([ADR-0057](0057-multi-messenger-ingress.md)) makes that migration mechanical: implement adapter + flip routing config + drain Twilio.

### Compliance and data residency

- Twilio's data-residency footprint is audited per market. EU traffic (Paris / Berlin / Rome) via Twilio Ireland (GDPR-compliant); US (LA) via Twilio US; for IN (Mumbai) we prefer MSG91 native (per [ADR-0095](0095-trai-dlt-sms-msg91.md) for TRAI DLT compliance) over Twilio gateway when DLT registration is the bottleneck.
- PII redaction at the [ADR-0012](0012-log-payload-sanitisation.md) layer applies to Twilio webhook payloads identically to other adapters.
- Twilio Conversations stores message history on Twilio's side; we set retention to the minimum (7 days) since our `interactions` mirror is the source of truth. Cost saving + reduced exposure surface.

### Observability

- `bot_twilio_inbound_total{sub_channel, kind}` — counter.
- `bot_twilio_outbound_total{sub_channel, deliverability, segments}` — counter.
- `bot_twilio_signature_failure_total` — counter.
- `bot_twilio_message_cost_usd_total{sub_channel}` — counter.
- `bot_twilio_active_conversations_gauge{sub_channel}` — gauge; pulled from Twilio's Conversations API on a 5-minute interval.
- Standard `bot_inbound_events_total` / `bot_outbound_attempts_total` from [ADR-0057](0057-multi-messenger-ingress.md) carry `platform_id="twilio_gateway"` so dashboards aggregate across native + gateway uniformly.

## Consequences

**Easier:**
- Adding a non-priority channel is a routing config change, not a new adapter.
- One operational story for a fan-out of channels: one webhook, one signature scheme, one secret to rotate.
- Migration off Twilio is bounded — we own identity and conversation history; channels can be re-added natively as volume justifies.

**Harder:**
- Per-message cost on Twilio compounds at volume. The `bot_twilio_message_cost_usd_total` line in [ADR-0033](0033-cost-model-methodology.md) needs eyes monthly.
- Sub-channel UX inconsistencies leak through (SMS has no buttons, WhatsApp has 24h session windows, webchat is session-bound). Handlers must respect `deliverability` feedback.
- A Twilio outage takes out every sub-channel routed through it simultaneously; native adapters are unaffected.
- Twilio's data-residency footprint constrains which markets can route through it.

## Alternatives considered

### Twilio for *all* channels (no native adapters)

Cleanest deployment story. Loses every native UX (Telegram inline keyboards, WhatsApp Business, iMessage list pickers) — Twilio's lowest-common-denominator API cannot render most of them. Vendor lock on the entire ingress story. **Rejected.**

### Sinch instead of Twilio

Sinch has stronger Asia coverage and historically deeper APAC carrier relationships. Mature competitor. Worth re-evaluating at decision time if our Asian sub-channels grow past Twilio's coverage. The architectural shape of this ADR (native adapters + one gateway adapter + identity in our DB) is identical regardless of which gateway we pick. **Deferred to selection time**; default Twilio for ecosystem maturity.

### MessageBird / Bird

Strong EU posture, less mature elsewhere. Same architectural fit as Sinch. **Deferred** to selection time.

### Build the gateway ourselves (one adapter per channel, no vendor)

We already do that for the platforms we care about ([ADR-0057](0057-multi-messenger-ingress.md)). Doing it for every channel is operationally untenable; the whole point of the gateway is to amortise integration cost across channels we'd only operate occasionally. **Rejected** as a complete strategy; we keep building native adapters for the channels that justify the investment.

### Skip the gateway entirely; only native adapters; refuse to add channels we don't natively support

Honest position. Limits our market reach when, e.g., a Vietnam pop-up location wants Zalo. The gateway's reason for existing is to make "yes" cheap on those questions. **Rejected.**
