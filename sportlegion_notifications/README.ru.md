# sportlegion_notifications

> Outbound fan-out — push / email / SMS / messenger шаблоны, per-locale rendering, enforcement messaging-window, quiet hours.

**Язык:** [English](README.md) · Русский

## 1. Назначение и bounded context

`sportlegion_notifications` — **outbound delivery hub** платформы. Каждое сообщение, уходящее пользователю — booking confirmation email, class-reminder push, payment-failed SMS, WhatsApp Business reactivation prompt — проходит через этот сервис. Владеет шаблонизацией, выбором канала, locale rendering, отслеживанием deliverability и platform-specific enforcement messaging-window.

Bounded context покрывает:

- **Channel adapters.** SendGrid (email), Twilio (SMS — global) и **MSG91** (SMS — IN, TRAI DLT-compliant по [ADR-0095](../docs/adr/0095-trai-dlt-sms-msg91.md)), FCM (Android push), APNs (iOS push), Telegram Bot API, WhatsApp Business Cloud API через BSP Gupshup (по [ADR-0094](../docs/adr/0094-whatsapp-business-api-bsp.md)), Facebook Messenger, iMessage Business — абстрагированы за единым интерфейсом `ChannelTransport`.
- **Templating и локализация.** Jinja2-шаблоны per channel × per locale, с brand-and-tenant overrides; per-locale rendering для английского, французского, немецкого, итальянского, хинди — плюс русский для диаспоры по всем locations.
- **Delivery orchestration.** Выбирает channel(s) по user preferences и event severity; каскадирует fallbacks (push → SMS → email).
- **Messaging-window enforcement.** У каждой платформы свои outbound-правила — Facebook Messenger 24h standard messaging window плюс tags, WhatsApp Business строгое 24h customer-service window, iMessage business-only после первого user message. Сервис отказывается отправлять out-of-window сообщения и маршрутизирует их в fallback-канал.
- **Quiet hours и rate limiting.** Per-tenant и per-user quiet hours enforced на границе сервиса; per-channel rate limits во избежание provider throttling.
- **Deliverability tracking.** Персистит delivery status, open / click events от провайдеров, bounce и complaint signals.

Out of scope: inbound messenger ingress (`sportlegion_bot`), генерация бизнес-событий (каждый upstream сервис публикует свои, этот их потребляет), real-time UI updates (`sportlegion_realtime`).

## 2. Public surface

### REST API

Версионирован под `/api/v1/...`, контракт в `docs/openapi/notifications.yaml`:

- `/api/v1/templates/...` — CRUD шаблонов (admin), preview, locale resolution.
- `/api/v1/preferences/...` — notification preferences пользователя (channel opt-in / opt-out, quiet hours).
- `/api/v1/dispatch/...` — programmatic dispatch endpoint для one-off transactional messages.
- `/api/v1/deliveries/...` — read-only delivery status, audit trail.

Все endpoints требуют service JWT или staff JWT. Конечные пользователи управляют своими preferences опосредованно через profile endpoints `sportlegion_booking`, которые делегируют сюда.

### Публикуемые события

Публикуются в topic exchange `sportlegion.notifications.events`:

- `notification.dispatched.v1` — сообщение передано провайдеру.
- `notification.delivered.v1` — провайдер подтвердил доставку.
- `notification.failed.v1` — провайдер отклонил / не смог доставить.
- `notification.bounced.v1` — hard bounce; кандидат на suppression-list.
- `notification.bot_dispatch.v1` — outbound сообщение, маршрутизированное через transport `sportlegion_bot` (бот владеет messenger-send вызовом).

### Потребляемые события

Подписан широко на event streams каждого upstream-сервиса:

- Из `sportlegion.booking.events`: `booking.confirmed.v1`, `booking.cancelled.v1`, `booking.completed.v1`, `booking.no_show.v1`, `class.scheduled.v1` (зарегистрированные пользователи), `session.rescheduled.v1`.
- Из `sportlegion.payment.events`: `payment.failed.v1`, `subscription.payment_method_failed.v1`, `subscription.cancelled.v1`, `dispute.opened.v1`.
- Из `sportlegion.ai.events`: `ai.recommendation_generated.v1`, `ai.wearable_anomaly_detected.v1`.

Каждое событие маппится на notification policy; policy решает channel(s), template и severity.

### Real-time каналы

Нет. `sportlegion_notifications` строго outbound; in-app real-time updates принадлежат `sportlegion_realtime`.

## 3. Зависимости

### Внутренние зависимости

- **Postgres** — владеет БД `sportlegion_notifications_db` (по [ADR-0072](../docs/adr/0072-database-per-service.md)) для шаблонов, user preferences, delivery journal, suppression list.
- **Redis (shared)** — distributed rate-limit counters per channel × per provider, idempotency keys для dispatch.
- **RabbitMQ** — публикует notification-события, потребляет из каждого upstream-домена.
- **HashiCorp Vault** — provider API keys и credentials (по [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — синхронный HTTP для user profile, locale, и contact-channel resolution.
- **`sportlegion_bot`** — destination для отправок в messenger-каналы (бот владеет реальным вызовом messenger Send API, чтобы token / session ownership был в одном месте).

### Внешние зависимости

- **SendGrid API** (`api.sendgrid.com`) — transactional email.
- **Twilio API** (`api.twilio.com`) — SMS, voice (поздняя фаза).
- **Firebase Cloud Messaging (FCM)** — Android push.
- **Apple Push Notification service (APNs)** — iOS push.
- **WhatsApp Business Cloud API** (через BSP Gupshup), **Facebook Messenger**, **iMessage Business** — messenger transports (вызовы воронкой через `sportlegion_bot` для co-location токенов).
- **MSG91** (`api.msg91.com`) — SMS для IN-tenant'ов с TRAI DLT scrubbed templates (по [ADR-0095](../docs/adr/0095-trai-dlt-sms-msg91.md)).
- **Exotel** (`api.exotel.com`) — voice / IVR fallback для IN-tenant'ов (по [ADR-0105](../docs/adr/0105-voice-ivr-exotel-fallback.md)).

## 4. Конфигурация

### Переменные окружения

Префикс `SPORTLEGION_NOTIFICATIONS_`, см. [sportlegion_notifications/config.py](config.py) для типизированной схемы. Обязательные:

- `DATABASE_URL` — Postgres DSN.
- `REDIS_SHARED_URL` — rate-limit и idempotency.
- `RABBITMQ_URL` — AMQP DSN.
- `BOOKING_SERVICE_URL`, `BOT_SERVICE_URL` — internal HTTP targets.
- `SENDGRID_API_KEY_REF`, `TWILIO_ACCOUNT_SID_REF`, `TWILIO_AUTH_TOKEN_REF` — Vault references.
- `FCM_SERVICE_ACCOUNT_REF`, `APNS_KEY_REF`, `APNS_KEY_ID`, `APNS_TEAM_ID` — push provider credentials.

### Vault paths

- `secret/sportlegion/notifications/sendgrid` — SendGrid API key per environment.
- `secret/sportlegion/notifications/twilio/{tenant_id}` — per-tenant Twilio sub-account.
- `secret/sportlegion/notifications/fcm/service-account` — FCM service account JSON.
- `secret/sportlegion/notifications/apns/p8-key` — APNs `.p8` token signing key.
- `database/creds/notifications-rw`, `database/creds/notifications-ro` — dynamic Postgres credentials.

### Feature flags

Читаются из центрального feature-flag store (по [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Релевантные notification-флаги: `sendgrid_enabled`, `twilio_enabled`, `msg91_enabled` (IN-DLT SMS), `push_fcm_enabled`, `push_apns_enabled`, `whatsapp_business_outbound_enabled`, `exotel_voice_enabled`, `quiet_hours_enforcement`, `cascade_fallback_enabled`.

## 5. Локальная разработка

### Prerequisites

- Python 3.12 с проектным `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `vault-dev`, `otel-collector`, `mailhog` (local SMTP catch-all).
- Provider sandbox credentials в dev `.env` (SendGrid sandbox mode, Twilio test credentials).

### Запуск сервиса

```bash
docker compose up -d postgres redis rabbitmq vault-dev otel-collector mailhog
make migrate svc=notifications
make run svc=notifications
```

Сервис биндится на `127.0.0.1:8005`. В development emails маршрутизируются в MailHog (`http://localhost:8025`); SMS уходят в Twilio test mode (без реальной доставки); push-провайдеры используют sandbox endpoints.

### Запуск тестов

```bash
make test svc=notifications
make test svc=notifications type=e2e
```

End-to-end тесты используют provider mock servers и ассертят против delivery journal — никакого реального provider traffic.

### Миграции

```bash
make migrate svc=notifications
make migrate-rev svc=notifications msg="add suppression list"
make migrate-down svc=notifications
```

## 6. SLO и SLA

`sportlegion_notifications` — **Tier 2** сервис (его деградация не блокирует transactional flows; affected messages retry из DLX queue). Targets по [docs/quality-targets.ru.md](../docs/quality-targets.ru.md):

- Availability: **99.9%**.
- Dispatch latency p95: **≤2 с** end-to-end от upstream-события до provider hand-off.
- Provider-reported delivery rate (email): **≥98%** sliding 7-day window.
- Provider-reported delivery rate (SMS): **≥95%** (carrier filtering реален и вне нашего контроля).
- RTO: **≤2 минуты**.
- RPO: **≤1 минута** для delivery journal; in-flight DLX messages могут retry'нуться.

## 7. Cross-references

### Связанные ADR

Notifications и каналы: [0011](../docs/adr/0011-interaction-log-vs-audit-log.md), [0012](../docs/adr/0012-log-payload-sanitisation.md), [0013](../docs/adr/0013-i18n-via-jsonb.md), [0057](../docs/adr/0057-multi-messenger-ingress.md), [0059](../docs/adr/0059-omnichannel-messenger-gateway.md).

Надёжность и безопасность: [0006](../docs/adr/0006-fail-open-for-auxiliary-systems.md), [0029](../docs/adr/0029-ai-security-posture.md), [0038](../docs/adr/0038-secrets-rotation-policy.md), [0039](../docs/adr/0039-web-security-posture.md).

Платформа и инфраструктура: [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md).

Межсервисные контракты: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### Системная документация

- [docs/ARCHITECTURE.ru.md](../docs/ARCHITECTURE.ru.md) — runtime-топология и карта сервисов.
- [docs/DESIGN.ru.md](../docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [docs/ROADMAP.ru.md](../docs/ROADMAP.ru.md) — фазированный план поставки.
- [docs/quality-targets.ru.md](../docs/quality-targets.ru.md) — каталог SLO / SLI / SLA.
- [docs/adr/](../docs/adr/) — полный индекс ADR.
