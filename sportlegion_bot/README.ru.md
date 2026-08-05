# sportlegion_bot

> Multi-messenger ingress — Telegram-first сегодня, WhatsApp Business (Cloud API через BSP) / Facebook Messenger / iMessage адаптеры в более поздних фазах.

**Язык:** [English](README.md) · Русский

## 1. Назначение и bounded context

`sportlegion_bot` — **inbound messenger gateway** платформы. Владеет conversational surface, через который конечные пользователи общаются со SportLegion в выбранном ими мессенджере: ищут сессии, бронируют слот, регистрируются на класс, спрашивают рекомендации на основе данных wearables или общаются с AI-ассистентом.

Bounded context покрывает:

- **Multi-messenger ingress.** Aiogram-based Telegram-адаптер сегодня; WhatsApp Business Cloud API (по [ADR-0094](../docs/adr/0094-whatsapp-business-api-bsp.md)), Facebook Messenger и iMessage Business адаптеры в поздних фазах (по [ADR-0057](../docs/adr/0057-multi-messenger-ingress.md), [ADR-0059](../docs/adr/0059-omnichannel-messenger-gateway.md)).
- **Per-tenant routing бота.** Каждый tenant приносит свой bot token и webhook path; gateway резолвит `tenant_id` из inbound webhook URL или токена до любого downstream-вызова.
- **Session и dialog state.** FSM state в shared Redis для multi-step потоков (booking wizard, payment confirmation handoff, profile completion).
- **Identity bridging.** Маппит messenger user IDs на платформенный `user_id` через user directory `sportlegion_booking`; обрабатывает first-time linking и OAuth-driven account merge.
- **Inbound webhook ingress.** Telegram webhook endpoint по [ADR-0047](../docs/adr/0047-telegram-webhook-ingress.md); каждый будущий канал добавляет свой ingress endpoint за тем же edge.
- **Interaction log.** Структурированный log inbound-сообщений, санитизированный по [ADR-0012](../docs/adr/0012-log-payload-sanitisation.md), используется `sportlegion_ai` и `sportlegion_warehouse`.

Out of scope: outbound fan-out уведомлений (`sportlegion_notifications`), бизнес-логика бронирований (`sportlegion_booking`), AI reasoning (`sportlegion_ai` — бот делегирует диалоги ему).

## 2. Public surface

### REST API

Бот экспонирует только **inbound webhook endpoints** для messenger-платформ; client-facing REST API у него нет. Endpoints монтируются под `/webhooks/...` и path каждой платформы включает tenant-scoped secret token в URL (по [ADR-0047](../docs/adr/0047-telegram-webhook-ingress.md)):

- `/webhooks/telegram/{tenant_secret}` — Telegram Bot API webhook.
- `/webhooks/whatsapp-business/{tenant_secret}` — WhatsApp Business Cloud API webhook (поздняя фаза, через BSP по [ADR-0094](../docs/adr/0094-whatsapp-business-api-bsp.md)).
- `/webhooks/messenger/{tenant_secret}` — Facebook Messenger callback (поздняя фаза).
- `/webhooks/imessage/{tenant_secret}` — iMessage Business callback (поздняя фаза).

### Публикуемые события

Публикуются в topic exchange `sportlegion.bot.events`:

- `bot.message_received.v1` — inbound сообщение пользователя после tenant resolution и санитизации.
- `bot.command_invoked.v1` — slash-команда или postback button.
- `bot.user_linked.v1` — messenger identity связан с платформенным пользователем.
- `bot.user_unlinked.v1` — пользователь отозвал привязку.

Эти события потребляются прежде всего `sportlegion_ai` (для conversational pipeline) и `sportlegion_warehouse` (interaction analytics).

### Потребляемые события

- Из `sportlegion.notifications.events`: `notification.bot_dispatch.v1` — outbound сообщение, которое `sportlegion_notifications` решил доставить через transport этого бота. Бот вызывает messenger Send API и репортит delivery status обратно.

### Real-time каналы

Нет. Бот — webhook-driven сервис; не держит WebSocket-соединений с клиентами.

## 3. Зависимости

### Внутренние зависимости

- **Реляционного стора нет.** Сервис не владеет базой, по [ADR-0072](../docs/adr/0072-database-per-service.md). Состояние диалога и messenger-identity маппинг живут в Redis — host-local для кэша, shared для FSM-состояния между хостами ([ADR-0031](../docs/adr/0031-active-active-application-deployment.md)). Долговечная identity принадлежит `sportlegion_booking` и берётся через его API; брони живут в `sportlegion_booking_db`.
- **Redis (shared)** — FSM state для multi-step диалогов, idempotency keys для inbound webhook redelivery, distributed rate limit per user.
- **RabbitMQ** — публикует inbound interaction events, потребляет outbound dispatch events.
- **HashiCorp Vault** — токены ботов, webhook secrets, signing keys (по [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — синхронный HTTP для user lookup, account linking, profile reads (service JWT по [ADR-0080](../docs/adr/0080-service-to-service-auth.md)).
- **`sportlegion_ai`** — синхронный HTTP для conversational responses; бот — тонкий шим, AI-сервис владеет reasoning'ом.

### Внешние зависимости

- **Telegram Bot API** (`api.telegram.org`) — webhook ingress и `sendMessage` egress.
- **WhatsApp Business Cloud API** через BSP Gupshup (поздняя фаза) — строгое 24-часовое customer-service window плюс pre-approved templates вне окна; форма интеграции по [ADR-0094](../docs/adr/0094-whatsapp-business-api-bsp.md).
- **Facebook Messenger Platform API** (поздняя фаза) — 24-часовое standard messaging window плюс message tags.
- **iMessage Business** (поздняя фаза) — требуется регистрация в Apple Business Register.

## 4. Конфигурация

### Переменные окружения

Префикс `SPORTLEGION_BOT_`, см. [sportlegion_bot/config.py](config.py) для типизированной схемы. Обязательные:

- `TELEGRAM_BOT_TOKEN_REF`, `TELEGRAM_WEBHOOK_SECRET_REF` — Vault-ссылки.
- `TELEGRAM_WEBHOOK_URL` — публичный webhook URL за Cloudflare.
- `BOOKING_API_BASE_URL` — внутренний URL для downstream HTTP-вызовов.
- `REDIS_LOCAL_URL` — host-local кэш.
- `REDIS_SHARED_URL` — shared Redis для FSM-состояния и rate limiting.

`DATABASE_URL` нет — см. *Внутренние зависимости* выше. Все настройки, обязательные и опциональные, перечислены в [`.env.example`](../.env.example).

### Vault paths

- `secret/sportlegion/bot/telegram/tokens/{tenant_id}` — per-tenant Telegram bot token.
- `secret/sportlegion/bot/whatsapp-business/credentials/{tenant_id}` — credentials WhatsApp Business Cloud API (поздняя фаза): WABA ID, phone number ID, system user access token, app secret, webhook verify token.
- `secret/sportlegion/bot/webhook-secret-derivation` — HMAC key для derivation per-tenant webhook secrets.

Роли `database/creds/` нет: у бота нет базы, значит Vault нечему выдавать учётки.

### Feature flags

Читаются из центрального feature-flag store (по [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Релевантные bot-флаги: `whatsapp_business_adapter_enabled`, `messenger_adapter_enabled`, `imessage_adapter_enabled`, `bot_ai_handoff_enabled`.

## 5. Локальная разработка

### Prerequisites

- Python 3.12 с проектным `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- Telegram bot token от BotFather для разработки (хранится в dev `.env`).
- Для inbound webhook-тестов: `ngrok` или `cloudflared` tunnel на локальный порт.

### Запуск сервиса

```bash
docker compose up -d redis rabbitmq vault-dev otel-collector
make run svc=bot
```

Сервис биндится на `127.0.0.1:8002`. В development можно использовать Telegram long-polling вместо webhooks через `SPORTLEGION_BOT_TELEGRAM_USE_LONG_POLLING=true`.

### Запуск тестов

```bash
make test svc=bot
make test svc=bot type=e2e
```

End-to-end тесты используют Telegram Bot API test environment (тестовый дата-центр `api.telegram.org`).

### Миграции

Их нет. Схемы, которую надо мигрировать, у бота нет — состояние это ключи Redis с TTL, а TTL не миграция.

## 6. SLO и SLA

`sportlegion_bot` — **Tier 2** сервис (его деградация не блокирует прямое использование платформы через web/API). Targets по [docs/quality-targets.ru.md](../docs/quality-targets.ru.md):

- Availability: **99.9%** (≤8.7 часов downtime в год).
- Latency p95: **≤300 ms** для webhook ack (Telegram дропает update если не ack'нут в ~60 с, но мы целимся на два порядка ниже).
- Outbound delivery latency p95: **≤2 с** end-to-end от upstream-события до вызова messenger Send API.
- RTO: **≤2 минуты**.
- RPO: **≤1 минута** для messenger-identity маппинга; потерянный dialog FSM приемлем.

## 7. Cross-references

### Связанные ADR

Messenger ingress: [0047](../docs/adr/0047-telegram-webhook-ingress.md), [0057](../docs/adr/0057-multi-messenger-ingress.md), [0058](../docs/adr/0058-oauth-identity-providers.md), [0059](../docs/adr/0059-omnichannel-messenger-gateway.md).

Логирование и безопасность: [0011](../docs/adr/0011-interaction-log-vs-audit-log.md), [0012](../docs/adr/0012-log-payload-sanitisation.md), [0029](../docs/adr/0029-ai-security-posture.md), [0039](../docs/adr/0039-web-security-posture.md).

Платформа и инфраструктура: [0014](../docs/adr/0014-auth-jwt-rotation.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md).

Межсервисные контракты: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### Системная документация

- [docs/ARCHITECTURE.ru.md](../docs/ARCHITECTURE.ru.md) — runtime-топология и карта сервисов.
- [docs/DESIGN.ru.md](../docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [docs/ROADMAP.ru.md](../docs/ROADMAP.ru.md) — фазированный план поставки.
- [docs/quality-targets.ru.md](../docs/quality-targets.ru.md) — каталог SLO / SLI / SLA.
- [docs/adr/](../docs/adr/) — полный индекс ADR.
