# sportlegion_notifications

> Outbound fan-out — push / email / SMS / messenger templates, per-locale rendering, messaging-window enforcement, quiet hours.

**Language:** English · [Русский](README.ru.md)

## 1. Purpose and bounded context

`sportlegion_notifications` is the **outbound delivery hub** of the platform. Every message that leaves to a user — booking confirmation email, class-reminder push, payment-failed SMS, WhatsApp Business reactivation prompt — flows through this service. It owns templating, channel selection, locale rendering, deliverability tracking, and platform-specific messaging-window enforcement.

Bounded context covers:

- **Channel adapters.** SendGrid (email), Twilio (SMS — global) and **MSG91** (SMS — IN, TRAI DLT-compliant per [ADR-0095](../docs/adr/0095-trai-dlt-sms-msg91.md)), FCM (Android push), APNs (iOS push), Telegram Bot API, WhatsApp Business Cloud API via BSP Gupshup (per [ADR-0094](../docs/adr/0094-whatsapp-business-api-bsp.md)), Facebook Messenger, iMessage Business — abstracted behind a uniform `ChannelTransport` interface.
- **Templating and localisation.** Jinja2 templates per channel × per locale, served with brand-and-tenant overrides; per-locale rendering for English, French, German, Italian, Hindi — plus Russian for the diaspora across all locations.
- **Delivery orchestration.** Selects channel(s) per user preferences and per event severity; cascades fallbacks (push → SMS → email).
- **Messaging-window enforcement.** Each platform has its own outbound rules — Facebook Messenger 24h standard messaging window plus tags, WhatsApp Business strict 24h customer-service window, iMessage business-only after first user message. The service refuses to send out-of-window messages and routes them to a fallback channel.
- **Quiet hours and rate limiting.** Per-tenant and per-user quiet hours enforced at the service boundary; per-channel rate limits to avoid provider throttling.
- **Deliverability tracking.** Persists delivery status, open / click events from providers, bounce and complaint signals.

Out of scope: inbound messenger ingress (`sportlegion_bot`), business event generation (each upstream service publishes its own events; this service consumes them), real-time UI updates (`sportlegion_realtime`).

## 2. Public surface

### REST API

Versioned under `/api/v1/...`, contract in `docs/openapi/notifications.yaml`:

- `/api/v1/templates/...` — template CRUD (admin), preview, locale resolution.
- `/api/v1/preferences/...` — user notification preferences (channel opt-in / opt-out, quiet hours).
- `/api/v1/dispatch/...` — programmatic dispatch endpoint for one-off transactional messages.
- `/api/v1/deliveries/...` — read-only delivery status, audit trail.

All endpoints require service JWT or staff JWT. End users manage their preferences indirectly through `sportlegion_booking` profile endpoints, which delegate here.

### Events published

Published to topic exchange `sportlegion.notifications.events`:

- `notification.dispatched.v1` — message handed off to provider.
- `notification.delivered.v1` — provider confirmed delivery.
- `notification.failed.v1` — provider rejected / could not deliver.
- `notification.bounced.v1` — hard bounce; suppression-list candidate.
- `notification.bot_dispatch.v1` — outbound message routed via `sportlegion_bot` transport (the bot owns the messenger-send call).

### Events consumed

Subscribes broadly to event streams of every upstream service:

- From `sportlegion.booking.events`: `booking.confirmed.v1`, `booking.cancelled.v1`, `booking.completed.v1`, `booking.no_show.v1`, `class.scheduled.v1` (registered users), `session.rescheduled.v1`.
- From `sportlegion.payment.events`: `payment.failed.v1`, `subscription.payment_method_failed.v1`, `subscription.cancelled.v1`, `dispute.opened.v1`.
- From `sportlegion.ai.events`: `ai.recommendation_generated.v1`, `ai.wearable_anomaly_detected.v1`.

Each event maps to a notification policy; the policy decides channel(s), template, and severity.

### Real-time channels

None. `sportlegion_notifications` is strictly outbound; in-app real-time updates are owned by `sportlegion_realtime`.

## 3. Dependencies

### Internal dependencies

- **Postgres** — owns database `sportlegion_notifications_db` (per [ADR-0072](../docs/adr/0072-database-per-service.md)) for templates, user preferences, delivery journal, suppression list.
- **Redis (shared)** — distributed rate-limit counters per channel × per provider, idempotency keys for dispatch.
- **RabbitMQ** — publishes notification events, consumes from every upstream domain.
- **HashiCorp Vault** — provider API keys and credentials (per [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — synchronous HTTP for user profile, locale, and contact-channel resolution.
- **`sportlegion_bot`** — dispatch destination for messenger-channel sends (the bot owns the actual messenger Send API call to keep token / session ownership in one place).

### External dependencies

- **SendGrid API** (`api.sendgrid.com`) — transactional email.
- **Twilio API** (`api.twilio.com`) — SMS, voice (later phase).
- **Firebase Cloud Messaging (FCM)** — Android push.
- **Apple Push Notification service (APNs)** — iOS push.
- **WhatsApp Business Cloud API** (via BSP Gupshup), **Facebook Messenger**, **iMessage Business** — messenger transports (calls funnel through `sportlegion_bot` for token co-location).
- **MSG91** (`api.msg91.com`) — SMS for IN tenants with TRAI DLT scrubbed templates (per [ADR-0095](../docs/adr/0095-trai-dlt-sms-msg91.md)).
- **Exotel** (`api.exotel.com`) — voice / IVR fallback for IN tenants (per [ADR-0105](../docs/adr/0105-voice-ivr-exotel-fallback.md)).

## 4. Configuration

### Environment variables

Prefix `SPORTLEGION_NOTIFICATIONS_`, see [sportlegion_notifications/config.py](config.py) for the typed schema. Required:

- `DATABASE_URL` — Postgres DSN.
- `REDIS_SHARED_URL` — rate-limit and idempotency.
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

Read from the central feature-flag store (per [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Notification-relevant flags include `sendgrid_enabled`, `twilio_enabled`, `msg91_enabled` (IN-DLT SMS), `push_fcm_enabled`, `push_apns_enabled`, `whatsapp_business_outbound_enabled`, `exotel_voice_enabled`, `quiet_hours_enforcement`, `cascade_fallback_enabled`.

## 5. Local development

### Prerequisites

- Python 3.12 with the project's `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `vault-dev`, `otel-collector`, `mailhog` (local SMTP catch-all).
- Provider sandbox credentials in dev `.env` (SendGrid sandbox mode, Twilio test credentials).

### Running the service

```bash
docker compose up -d postgres redis rabbitmq vault-dev otel-collector mailhog
make migrate svc=notifications
make run svc=notifications
```

The service binds to `127.0.0.1:8005`. In development emails route to MailHog (`http://localhost:8025`); SMS go to Twilio test mode (no real delivery); push providers use their sandbox endpoints.

### Running tests

```bash
make test svc=notifications
make test svc=notifications type=e2e
```

End-to-end tests use provider mock servers and assert against the delivery journal — no real provider traffic.

### Migrations

```bash
make migrate svc=notifications
make migrate-rev svc=notifications msg="add suppression list"
make migrate-down svc=notifications
```

## 6. SLOs and SLAs

`sportlegion_notifications` is a **Tier 2** service (degraded delivery does not block transactional flows; affected messages retry from the DLX queue). Targets per [docs/quality-targets.md](../docs/quality-targets.md):

- Availability: **99.9%**.
- Dispatch latency p95: **≤2 s** end-to-end from upstream event to provider hand-off.
- Provider-reported delivery rate (email): **≥98%** sliding 7-day window.
- Provider-reported delivery rate (SMS): **≥95%** (carrier filtering is real and outside our control).
- RTO: **≤2 minutes**.
- RPO: **≤1 minute** for delivery journal; in-flight DLX messages may retry.

## 7. Cross-references

### Related ADRs

Notifications and channels: [0011](../docs/adr/0011-interaction-log-vs-audit-log.md), [0012](../docs/adr/0012-log-payload-sanitisation.md), [0013](../docs/adr/0013-i18n-via-jsonb.md), [0057](../docs/adr/0057-multi-messenger-ingress.md), [0059](../docs/adr/0059-omnichannel-messenger-gateway.md).

Reliability and security: [0006](../docs/adr/0006-fail-open-for-auxiliary-systems.md), [0029](../docs/adr/0029-ai-security-posture.md), [0038](../docs/adr/0038-secrets-rotation-policy.md), [0039](../docs/adr/0039-web-security-posture.md).

Platform and infrastructure: [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md).

Inter-service contracts: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### System documentation

- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — runtime topology and service map.
- [docs/DESIGN.md](../docs/DESIGN.md) — domain model, invariants, data flows.
- [docs/ROADMAP.md](../docs/ROADMAP.md) — phased delivery plan.
- [docs/quality-targets.md](../docs/quality-targets.md) — SLO / SLI / SLA catalogue.
- [docs/adr/](../docs/adr/) — full ADR index.
