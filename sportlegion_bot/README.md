# sportlegion_bot

> Multi-messenger ingress — Telegram-first today, WhatsApp Business (Cloud API via BSP) / Facebook Messenger / iMessage adapters in later phases.

**Language:** English · [Русский](README.ru.md)

## 1. Purpose and bounded context

`sportlegion_bot` is the **inbound messenger gateway** of the platform. It owns the conversational surface where end users interact with SportLegion through the messenger of their choice — discover sessions, book a slot, register for a class, query their wearable-derived recommendations, or talk to the AI assistant.

Bounded context covers:

- **Multi-messenger ingress.** Aiogram-based Telegram adapter today; WhatsApp Business Cloud API (per [ADR-0094](../docs/adr/0094-whatsapp-business-api-bsp.md)), Facebook Messenger and iMessage Business adapters in later phases (per [ADR-0057](../docs/adr/0057-multi-messenger-ingress.md), [ADR-0059](../docs/adr/0059-omnichannel-messenger-gateway.md)).
- **Per-tenant bot routing.** Each tenant brings its own bot token and webhook path; the gateway resolves `tenant_id` from the inbound webhook URL or token before any downstream call.
- **Session and dialog state.** FSM state in shared Redis for multi-step flows (booking wizard, payment confirmation handoff, profile completion).
- **Identity bridging.** Maps messenger user IDs to platform `user_id` via the `sportlegion_booking` user directory; handles first-time linking and OAuth-driven account merge.
- **Inbound webhook ingress.** Telegram webhook endpoint per [ADR-0047](../docs/adr/0047-telegram-webhook-ingress.md); each future channel adds its own ingress endpoint behind the same edge.
- **Interaction log.** Structured log of inbound messages, sanitised per [ADR-0012](../docs/adr/0012-log-payload-sanitisation.md), used by `sportlegion_ai` and `sportlegion_warehouse`.

Out of scope: outbound notification fan-out (`sportlegion_notifications`), business logic of bookings (`sportlegion_booking`), AI reasoning (`sportlegion_ai` — the bot delegates conversations to it).

## 2. Public surface

### REST API

The bot exposes only **inbound webhook endpoints** for messenger platforms; it has no client-facing REST API. Endpoints are mounted under `/webhooks/...` and each platform's path includes a tenant-scoped secret token in the URL (per [ADR-0047](../docs/adr/0047-telegram-webhook-ingress.md)):

- `/webhooks/telegram/{tenant_secret}` — Telegram Bot API webhook.
- `/webhooks/whatsapp-business/{tenant_secret}` — WhatsApp Business Cloud API webhook (later phase, BSP-mediated per [ADR-0094](../docs/adr/0094-whatsapp-business-api-bsp.md)).
- `/webhooks/messenger/{tenant_secret}` — Facebook Messenger callback (later phase).
- `/webhooks/imessage/{tenant_secret}` — iMessage Business callback (later phase).

### Events published

Published to topic exchange `sportlegion.bot.events`:

- `bot.message_received.v1` — inbound user message after tenant resolution and sanitisation.
- `bot.command_invoked.v1` — slash-command or postback button.
- `bot.user_linked.v1` — messenger identity bound to a platform user.
- `bot.user_unlinked.v1` — user revoked the linkage.

These events are consumed primarily by `sportlegion_ai` (for the conversational pipeline) and `sportlegion_warehouse` (interaction analytics).

### Events consumed

- From `sportlegion.notifications.events`: `notification.bot_dispatch.v1` — outbound message that `sportlegion_notifications` has decided to deliver via this bot's transport. The bot calls the messenger Send API and reports delivery status back.

### Real-time channels

None. The bot is a webhook-driven service; it does not maintain WebSocket connections to clients.

## 3. Dependencies

### Internal dependencies

- **No relational store.** This service owns no database, per [ADR-0072](../docs/adr/0072-database-per-service.md). Dialog state and the messenger-identity mapping live in Redis — host-local for cache, shared for FSM state across hosts ([ADR-0031](../docs/adr/0031-active-active-application-deployment.md)). Durable identity belongs to `sportlegion_booking` and is reached over its API; bookings live in `sportlegion_booking_db`.
- **Redis (shared)** — FSM state for multi-step dialogs, idempotency keys for inbound webhook redelivery, distributed rate limit per user.
- **RabbitMQ** — publishes inbound interaction events, consumes outbound dispatch events.
- **HashiCorp Vault** — bot tokens, webhook secrets, signing keys (per [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — synchronous HTTP for user lookup, account linking, profile reads (service JWT per [ADR-0080](../docs/adr/0080-service-to-service-auth.md)).
- **`sportlegion_ai`** — synchronous HTTP for conversational responses; the bot is a thin shim, the AI service owns the reasoning.

### External dependencies

- **Telegram Bot API** (`api.telegram.org`) — webhook ingress and `sendMessage` egress.
- **WhatsApp Business Cloud API** via BSP Gupshup (later phase) — strict 24-hour customer-service window plus pre-approved templates outside that window; integration shape per [ADR-0094](../docs/adr/0094-whatsapp-business-api-bsp.md).
- **Facebook Messenger Platform API** (later phase) — 24-hour standard messaging window plus message tags.
- **iMessage Business** (later phase) — Apple Business Register registration required.

## 4. Configuration

### Environment variables

Prefix `SPORTLEGION_BOT_`, see [sportlegion_bot/config.py](config.py) for the typed schema. Required:

- `TELEGRAM_BOT_TOKEN_REF`, `TELEGRAM_WEBHOOK_SECRET_REF` — Vault references.
- `TELEGRAM_WEBHOOK_URL` — public webhook URL behind Cloudflare.
- `BOOKING_API_BASE_URL` — internal URL for downstream HTTP calls.
- `REDIS_LOCAL_URL` — host-local cache.
- `REDIS_SHARED_URL` — shared Redis for FSM state and rate limiting.

There is no `DATABASE_URL` — see *Internal dependencies* above. Every setting, required and optional, is listed in [`.env.example`](../.env.example).

### Vault paths

- `secret/sportlegion/bot/telegram/tokens/{tenant_id}` — per-tenant Telegram bot token.
- `secret/sportlegion/bot/whatsapp-business/credentials/{tenant_id}` — WhatsApp Business Cloud API credentials (later phase): WABA ID, phone number ID, system user access token, app secret, webhook verify token.
- `secret/sportlegion/bot/webhook-secret-derivation` — HMAC key for deriving per-tenant webhook secrets.

No `database/creds/` role: the bot has no database, so there is nothing for Vault to issue credentials against.

### Feature flags

Read from the central feature-flag store (per [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Bot-relevant flags include `whatsapp_business_adapter_enabled`, `messenger_adapter_enabled`, `imessage_adapter_enabled`, `bot_ai_handoff_enabled`.

## 5. Local development

### Prerequisites

- Python 3.12 with the project's `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- A Telegram bot token from BotFather for development (stored in dev `.env`).
- For inbound webhook testing: `ngrok` or `cloudflared` tunnel pointed at the local port.

### Running the service

```bash
docker compose up -d redis rabbitmq vault-dev otel-collector
make run svc=bot
```

The service binds to `127.0.0.1:8002`. In development you can also use Telegram long-polling instead of webhooks via `SPORTLEGION_BOT_TELEGRAM_USE_LONG_POLLING=true`.

### Running tests

```bash
make test svc=bot
make test svc=bot type=e2e
```

End-to-end tests use the Telegram Bot API test environment (`api.telegram.org`'s test datacenter).

### Migrations

None. The bot has no schema to migrate — its state is Redis keys with TTLs, and a TTL is not a migration.

## 6. SLOs and SLAs

`sportlegion_bot` is a **Tier 2** service (degraded service does not block direct platform usage via web/API). Targets per [docs/quality-targets.md](../docs/quality-targets.md):

- Availability: **99.9%** (≤8.7 hours downtime per year).
- Latency p95: **≤300 ms** for webhook ack (Telegram drops the update if not ack'd within ~60 s, but we target two orders of magnitude below).
- Outbound delivery latency p95: **≤2 s** end-to-end from upstream event to messenger Send API call.
- RTO: **≤2 minutes**.
- RPO: **≤1 minute** for messenger-identity mapping; lost dialog FSM is acceptable.

## 7. Cross-references

### Related ADRs

Messenger ingress: [0047](../docs/adr/0047-telegram-webhook-ingress.md), [0057](../docs/adr/0057-multi-messenger-ingress.md), [0058](../docs/adr/0058-oauth-identity-providers.md), [0059](../docs/adr/0059-omnichannel-messenger-gateway.md).

Logging and security: [0011](../docs/adr/0011-interaction-log-vs-audit-log.md), [0012](../docs/adr/0012-log-payload-sanitisation.md), [0029](../docs/adr/0029-ai-security-posture.md), [0039](../docs/adr/0039-web-security-posture.md).

Platform and infrastructure: [0014](../docs/adr/0014-auth-jwt-rotation.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md).

Inter-service contracts: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### System documentation

- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — runtime topology and service map.
- [docs/DESIGN.md](../docs/DESIGN.md) — domain model, invariants, data flows.
- [docs/ROADMAP.md](../docs/ROADMAP.md) — phased delivery plan.
- [docs/quality-targets.md](../docs/quality-targets.md) — SLO / SLI / SLA catalogue.
- [docs/adr/](../docs/adr/) — full ADR index.
