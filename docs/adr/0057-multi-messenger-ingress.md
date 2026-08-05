# 0057. Multi-messenger ingress — unified Conversation API

- **Status:** Proposed
- **Date:** 2026-04-24
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-24 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0047](0047-telegram-webhook-ingress.md) establishes the Telegram webhook flow. SportLegion operates physical gyms in Paris, Berlin, Rome, Los Angeles, and Mumbai. Telegram alone is not enough:

- **Paris** — Telegram low share; Facebook Messenger dominates. WhatsApp also has meaningful share but for the FR-only tenant we keep the WhatsApp Business adapter disabled at tenant-config level — the operational tax of the WhatsApp Business Cloud API (verification, template approval, 24h customer-service window) is not justified for an FR-only customer base where Messenger covers the same need with lower friction.
- **Berlin** — Telegram has meaningful share for Russian-speaking diaspora and tech-aware users; WhatsApp Business is the dominant consumer channel for German-speaking customers (broad national usage). Both adapters typically enabled for German tenants.
- **Rome** — WhatsApp Business is dominant (Italian consumer-messenger landscape is WhatsApp-centric); Telegram has meaningful diaspora and tech-segment share. Facebook Messenger usage in IT trails WhatsApp significantly.
- **Los Angeles** — Facebook Messenger and iMessage. Apple Business Chat / Messages for Business is the native iOS path.
- **Mumbai** — WhatsApp Business is the de-facto national channel. The WhatsApp Business Cloud API adapter (BSP-mediated per [ADR-0094](0094-whatsapp-business-api-bsp.md)) is mandatory for any IN-tenant configuration.

We need a single ingress story across these platforms that does not multiply the bot codebase by N. [ADR-0047](0047-telegram-webhook-ingress.md)'s patterns (webhook secrets, idempotency via `processed_updates`, FSM on shared Redis, async work via Celery) are reusable; what is missing is the abstraction.

This ADR defines the **native-adapter side** of the multi-messenger story. [ADR-0059](0059-omnichannel-messenger-gateway.md) defines the **escape hatch via Twilio Conversations** when the cost of another native adapter exceeds the operational simplification of a vendor.

## Decision

### Supported platforms (Phase A)

| Platform | Geography | Auth shape | Outbound rate limits | Native? |
| --- | --- | --- | --- | --- |
| Telegram Bot API | global (especially diaspora and tech-segment users across all locations) | bot token + webhook secret header | 30/s global, 1/s per chat | Native ([ADR-0047](0047-telegram-webhook-ingress.md)) |
| WhatsApp Business Cloud API (Meta, BSP-mediated) | IN (mandatory), tenant-toggleable elsewhere | WABA system user access token + Meta app secret + `x-hub-signature-256` HMAC-SHA256 + per-tenant webhook verify token | template-tier-based: 1k/24h initial, verified business unlocks higher tiers; 24h customer-service window for non-template outbound | Native (BSP Gupshup per [ADR-0094](0094-whatsapp-business-api-bsp.md)) |
| Facebook Messenger Platform | US / FR / global | Page access token + Meta app secret + `x-hub-signature-256` | per-page rate, calls/s | Native |
| Apple Messages for Business (iMessage) | US / Apple ecosystem | Apple Business Register provisioning + business-id | session-bounded, per-business throttle | Native |

**Explicitly excluded** (deferred indefinitely, not "later"):

- **Viber** — operational complexity disproportionate to RU/EE coverage we already get from Telegram. Revisit only with a concrete commercial requirement; not a design omission to be backfilled.
- **LINE** — JP/TW/KR-anchored channel, none of those geographies are in the SportLegion footprint after the IN repositioning. Adding it would be carrying-cost without coverage.

If Viber / LINE become required, the route is via [ADR-0059](0059-omnichannel-messenger-gateway.md) Twilio Conversations escape hatch, not a new native adapter.

### Adapter layout

```
sportlegion_bot/
├── adapters/
│   ├── base.py                      # MessengerAdapter Protocol
│   ├── telegram/
│   │   ├── webhook.py
│   │   ├── outbound.py
│   │   └── normalisation.py
│   ├── whatsapp_business/           # Meta Cloud API via BSP Gupshup (ADR-0094)
│   ├── messenger/
│   └── imessage/
├── conversation/
│   ├── api.py                       # unified ConversationEvent / ConversationReply contracts
│   ├── state.py                     # FSM on shared Redis, namespaced
│   └── routing.py                   # adapter dispatch by platform_id
└── handlers/                        # platform-agnostic logic, written against ConversationEvent
```

Every adapter implements the same `MessengerAdapter` Protocol:

```python
class MessengerAdapter(Protocol):
    platform_id: PlatformId          # closed enum {telegram, whatsapp_business, messenger, imessage}

    async def verify_webhook(self, request: Request) -> bool:
        """Validate webhook signature / secret. Returns False to reject 4xx."""

    async def parse_inbound(self, request: Request) -> list[ConversationEvent]:
        """Parse platform-specific payload to one or more normalised events."""

    async def send_reply(self, reply: ConversationReply) -> SendResult:
        """Render and POST to platform; respect rate limits."""

    async def fetch_attachment(self, attachment_ref: AttachmentRef) -> AsyncIterator[bytes]:
        """Stream attachment bytes (lazy; not buffered to memory)."""
```

### Unified contracts

```python
class ConversationEvent(BaseModel):
    platform_id: PlatformId
    platform_event_id: str                  # platform-native id, used for dedup
    conversation_id: str                    # platform_id + chat/channel scope
    sender: ConversationParty               # platform user id, hashed for logs
    received_at: datetime
    kind: Literal["message", "callback", "edited", "delivery_receipt", "read_receipt", "typing"]
    text: str | None
    attachments: list[AttachmentRef]
    locale_hint: str | None                 # platform-supplied if available
    raw_metadata: dict                      # platform-specific bag, opaque to handlers

class ConversationReply(BaseModel):
    platform_id: PlatformId
    conversation_id: str
    text: str | None
    attachments: list[AttachmentSpec]
    quick_replies: list[QuickReply] | None  # platform-renders if supported, otherwise text fallback
    in_reply_to: str | None                 # platform_event_id of the inbound being answered
```

Handlers (intent dispatch, RAG calls, booking flow) work against `ConversationEvent` only. The adapter renders `ConversationReply` per platform — platforms that don't support quick-reply buttons get plain text with the options inlined; platforms that don't support inline keyboards fall back to numbered choices.

### Idempotency, FSM, attachments — same pattern as [ADR-0047](0047-telegram-webhook-ingress.md), namespaced

Single `processed_events` table replaces Telegram-specific `processed_updates`:

```sql
CREATE TABLE processed_events (
    platform_id      TEXT NOT NULL,
    platform_event_id TEXT NOT NULL,
    received_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    replica_id       TEXT NOT NULL,
    status           TEXT NOT NULL,
    PRIMARY KEY (platform_id, platform_event_id)
);
```

FSM keys on shared Redis: `bot:fsm:{platform_id}:{conversation_id}:{sender_id}`. Outbound rate-limit buckets: `bot:rl:{platform_id}:{scope}` per platform's specific rate-limit shape.

Attachments: stream from platform → MinIO `uploads` per [ADR-0045](0045-object-storage-minio.md). `(platform_id, platform_attachment_id, s3_key, content_type)` row in Postgres.

### Webhook URLs

Each platform gets a versioned, platform-named endpoint:

```
POST /v1/hooks/telegram             (ADR-0047)
POST /v1/hooks/whatsapp-business    (ADR-0094 — BSP-mediated)
POST /v1/hooks/messenger
POST /v1/hooks/imessage
```

Cloudflare WAF allowlists each platform's published source IP ranges. Per-endpoint secret rotation per [ADR-0038](0038-secrets-rotation-policy.md).

### Outbound delivery

Per-platform rate limits live in the adapter; a global outbound queue per platform avoids cross-conversation interference. Failure handling per [ADR-0047](0047-telegram-webhook-ingress.md): 3 retries with exponential backoff, then drop with metric.

Templates / pre-approved-message restrictions vary by platform:

- **Messenger** has a 24-hour rolling window for non-template outbound; outside the window, only message-tags (e.g., `CONFIRMED_EVENT_UPDATE`) are permitted. Adapter enforces this — sending an out-of-window non-template message raises before hitting the wire.
- **WhatsApp Business Cloud API** has a strict 24-hour customer-service window after the user's last inbound message; outside the window, only Meta-pre-approved message templates (categorised `MARKETING` / `UTILITY` / `AUTHENTICATION`) may be sent. Adapter rejects unrecognised template names and rejects free-form sends that fall outside the window before they hit the wire.
- **iMessage Business Chat** sessions are user-initiated; we cannot push outbound first. Adapter rejects sends where the conversation has not been opened by the user side or has been idle past Apple's session window.
- **Telegram** is session-free at the API level; rate limits are the only constraint.

This per-platform messaging-window discipline is enforced in the adapter, not in handlers. Handlers see a `ConversationReply.deliverability` field with `("ok" | "out_of_session" | "template_required" | "rejected_by_policy")` after submission attempt.

### Locale handling

`locale_hint` from platform (Telegram `language_code`, Messenger `locale`, WhatsApp Business `wa_id`-derived locale where available) is a hint, not authoritative. The user's `User.preferred_locale` ([ADR-0013](0013-i18n-via-jsonb.md)) wins. First-touch users default to the platform hint, fallback chain runs as in [ADR-0013](0013-i18n-via-jsonb.md).

### Identity reconciliation

Each platform user identity is its own row in `external_identities(provider, external_user_id, user_id, linked_at)`. A single `User` may have multiple external identities (Telegram + Messenger + WhatsApp Business) linked over time. Linking flow: when a known user authenticates on a new platform, the bot offers an OTP-based link to their existing account ([ADR-0058](0058-oauth-identity-providers.md) covers OAuth-side identity, this row is the platform-bot side).

### What handlers must NOT do

- Reach into `event.raw_metadata` for business logic. That's a platform-leak that turns the abstraction into a fiction. Handlers may peek `raw_metadata` for telemetry only.
- Send platform-specific message types directly (e.g., constructing a Telegram inline-keyboard JSON). All outbound goes through `ConversationReply`; the adapter renders.
- Assume any quick-reply button will render — `quick_replies` is best-effort. Handlers always provide a text fallback.

### Observability

- `bot_inbound_events_total{platform_id, kind, outcome}` — counter.
- `bot_event_duplicate_total{platform_id}` — counter from `processed_events` ON CONFLICT path.
- `bot_outbound_attempts_total{platform_id, deliverability}` — counter.
- `bot_outbound_rate_limit_wait_seconds{platform_id}` — histogram.
- `bot_webhook_signature_failure_total{platform_id}` — should be ~0; non-zero is a probe or rotation glitch.
- `bot_external_identity_link_total{from_platform, to_platform}` — counter; visualises cross-platform user reconciliation.

## Consequences

**Easier:**
- Handler code is platform-agnostic; new platforms are an adapter, not a parallel codebase.
- One observability story (`platform_id` label everywhere).
- Same idempotency / FSM / rate-limit patterns across platforms.
- Adding or removing a platform is bounded to its adapter directory.

**Harder:**
- Per-platform messaging-window rules (Messenger 24h, WhatsApp Business 24h customer-service window + Meta template approval, iMessage user-initiated) require care; handlers that ignore deliverability feedback lose messages quietly. Adapter raises explicitly to prevent this.
- Each native adapter carries its own SDK / CVE surface ([ADR-0037](0037-dependency-security-and-sbom.md)).
- iMessage Business Chat onboarding (Apple Business Register) is manual and can take weeks; not blocking for launch but should be started early.

## Alternatives considered

### One adapter per platform, no unified contract

Just write five bots. Code duplication, divergent behaviour over time, inconsistent observability. **Rejected.**

### Twilio Conversations as the only ingress (no native adapters)

Cleaner deployment, single integration. Loses platform-native UX (Telegram's inline keyboards, WhatsApp Business's quick replies, Messenger templates) — the adapter abstraction would have to render all of those through Twilio's lowest-common-denominator API. Vendor lock + per-message cost on every interaction. **Rejected as default**, accepted as an escape hatch for platforms not worth a native adapter (see [ADR-0059](0059-omnichannel-messenger-gateway.md)).

### Add Viber / LINE natively now

For Viber and LINE neither geography (RU/EE for Viber; JP/TW/KR for LINE) is in the SportLegion footprint after the IN repositioning, so a native adapter would be carrying-cost without coverage. **Rejected.** If a real commercial need emerges, [ADR-0059](0059-omnichannel-messenger-gateway.md)'s Twilio escape hatch is the path. (WhatsApp Business is *not* in this list — it is a native adapter because IN's national channel is non-negotiable.)

### Use a third-party multi-messenger SDK (Botpress, Microsoft Bot Framework)

Adds a vendor dependency without giving us platform-native control. Botpress's abstraction has the same lowest-common-denominator issue as Twilio plus a heavier deployment. **Rejected.**

### Skip iMessage (deemed too operationally heavy)

Tempting given Apple Business Register friction. Rejected because Los Angeles is one of our locations and iMessage is the default message app on iOS in the US. Onboarding pain is a one-time cost; the channel coverage is permanent.
