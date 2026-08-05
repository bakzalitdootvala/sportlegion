# sportlegion_payments

> Интеграция платёжных провайдеров — адаптеры Stripe (EU + US, с SEPA Direct Debit по всему EU) / Razorpay / Cashfree, subscription lifecycle, идемпотентная обработка webhooks.

**Язык:** [English](README.md) · Русский

## 1. Назначение и bounded context

`sportlegion_payments` — сервис **движения денег и subscription-lifecycle**. Владеет всеми взаимодействиями с внешними платёжными провайдерами — drop-in charges, recurring subscription billing, refunds, chargebacks, dispute handling — и переводит provider-specific протоколы в единый внутренний контракт за абстракцией из [ADR-0015](../docs/adr/0015-payment-provider-abstraction.md).

Bounded context покрывает:

- **Multi-provider платежи.** Stripe (EU + US, с **SEPA Direct Debit** включённым по всем трём EU launch locations — Paris / Berlin / Rome — по [ADR-0068](../docs/adr/0068-subscription-billing.md); per-country default отражает local culture: Lastschrift в Berlin, prélèvement automatique в Paris, SDD/RID в Rome), Razorpay (IN primary, UPI AutoPay first-class) и Cashfree (IN secondary backup adapter по [ADR-0093](../docs/adr/0093-india-payment-providers.md)) как стартовый набор, с pluggable provider abstraction — добавление новых провайдеров не требует трогать consumers (по [ADR-0015](../docs/adr/0015-payment-provider-abstraction.md)).
- **Subscription billing.** Месячные и годовые memberships, prorated upgrades / downgrades, dunning, grace periods (по [ADR-0068](../docs/adr/0068-subscription-billing.md)).
- **Webhook ingestion.** Идемпотентный receiver provider-callbacks с HMAC-верификацией, replay-защитой и DLX retry на internal failure.
- **Charge orchestration.** Синхронные charge requests от `sportlegion_booking` (во время booking confirmation flow) и асинхронные subscription renewals.
- **Refund и dispute handling.** Refund issuance от staff actions; chargeback notifications маршрутизируются в staff через events.
- **Tax и compliance.** Per-tenant tax-rate resolution, генерация инвойсов, retention платёжных артефактов по regulatory requirements.

Out of scope: определение каталога и pricing (`sportlegion_booking` владеет `Pricing` aggregate; этот сервис его потребляет), notification delivery (`sportlegion_notifications` отправляет payment-related emails / messages), wallet или in-house balance — их нет, все деньги движутся через внешних провайдеров.

## 2. Public surface

### REST API

Версионирован под `/api/v1/...`, контракт в `docs/openapi/payments.yaml`:

- `/api/v1/charges/...` — create, capture, void; вызывается из `sportlegion_booking`.
- `/api/v1/subscriptions/...` — create, update, cancel, list invoices.
- `/api/v1/refunds/...` — issue refund (staff-initiated).
- `/api/v1/disputes/...` — list / read disputes; updates приходят через events.
- `/api/v1/payment-methods/...` — list, attach, detach сохранённых методов клиента.
- `/api/v1/invoices/...` — read-only доступ к сгенерированным инвойсам.

Все endpoints требуют service JWT (по [ADR-0080](../docs/adr/0080-service-to-service-auth.md)) — payment-сервис internal-only; user-facing surfaces идут через `sportlegion_booking`.

### Публикуемые события

Публикуются в topic exchange `sportlegion.payment.events`:

- `payment.completed.v1` — charge succeeded; потребляется `sportlegion_booking` для confirm hold.
- `payment.failed.v1` — charge declined или errored; потребляется `sportlegion_booking` для release hold.
- `payment.refunded.v1` — refund settled.
- `subscription.activated.v1` — first-time активация или reactivation.
- `subscription.renewed.v1` — recurring renewal succeeded.
- `subscription.cancelled.v1` — пользователем, staff, или из-за dunning failure.
- `subscription.payment_method_failed.v1` — вошли в dunning state.
- `dispute.opened.v1`, `dispute.resolved.v1`.

### Потребляемые события

- Из `sportlegion.booking.events`: `booking.requested.v1` — драйвит charge initiation, когда бронь несёт прикреплённый payment intent.
- Из `sportlegion.booking.events`: `booking.cancelled.v1` — может триггерить automatic refund по cancellation policy.

### Webhook endpoints

Provider-specific inbound webhooks под `/webhooks/...`:

- `/webhooks/stripe` — Stripe events (cards + SEPA Direct Debit settlement / mandate events); signature verification через Stripe webhook secret.
- `/webhooks/razorpay` — Razorpay callbacks.
- `/webhooks/cashfree` — Cashfree callbacks (`x-webhook-signature` HMAC-SHA256).

Все webhook handlers идемпотентны на event ID провайдера и используют SHA-256 idempotency keys по [ADR-0005](../docs/adr/0005-idempotency-via-sha256-keys.md).

## 3. Зависимости

### Внутренние зависимости

- **Postgres** — владеет БД `sportlegion_payments_db` (по [ADR-0072](../docs/adr/0072-database-per-service.md)) для charge ledger, subscription state, refund records, idempotency keys, webhook event journal.
- **Redis (shared)** — distributed locks для in-flight charges, rate limit на staff-initiated refund actions.
- **RabbitMQ** — публикует payment-события, потребляет booking-события.
- **HashiCorp Vault** — provider API keys, webhook signing secrets, signing certificates (по [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — синхронный HTTP для tenant pricing-policy lookup и customer profile resolution.

### Внешние зависимости

- **Stripe API** (`api.stripe.com`) — Payment Intents, Subscriptions, Customers, Webhooks, SEPA Direct Debit (cards + bank-debit для EU tenants).
- **Razorpay API** (`api.razorpay.com`) — IN primary tenants (UPI AutoPay, cards).
- **Cashfree API** (`api.cashfree.com`) — IN secondary backup adapter.

## 4. Конфигурация

### Переменные окружения

Префикс `SPORTLEGION_PAYMENTS_`, см. [sportlegion_payments/config.py](config.py) для типизированной схемы. Обязательные:

- `DATABASE_URL` — Postgres DSN.
- `REDIS_SHARED_URL` — distributed locks и rate limit.
- `RABBITMQ_URL` — AMQP DSN.
- `BOOKING_SERVICE_URL` — internal HTTP target.
- `STRIPE_API_KEY_REF`, `STRIPE_WEBHOOK_SECRET_REF` — Vault references.
- `RAZORPAY_CLIENT_KEY_REF`, `RAZORPAY_SECRET_KEY_REF` — Vault references.
- `CASHFREE_APP_ID_REF`, `CASHFREE_SECRET_KEY_REF` — Vault references.
- `WEBHOOK_BASE_URL` — публичный base URL, на который провайдеры могут достучаться (используется для регистрации webhooks).

### Vault paths

- `secret/sportlegion/payments/stripe/{environment}` — Stripe API key и webhook secret per environment (live / test).
- `secret/sportlegion/payments/razorpay/{tenant_id}` — per-tenant Razorpay credentials.
- `secret/sportlegion/payments/cashfree/{tenant_id}` — per-tenant Cashfree credentials.
- `database/creds/payments-rw`, `database/creds/payments-ro` — dynamic Postgres credentials.

### Feature flags

Читаются из центрального feature-flag store (по [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Релевантные payment-флаги: `stripe_provider_enabled`, `stripe_sepa_debit_enabled` (EU SEPA Direct Debit rail), `razorpay_provider_enabled`, `cashfree_provider_enabled`, `subscription_dunning_enabled`, `refund_auto_on_cancel`.

## 5. Локальная разработка

### Prerequisites

- Python 3.12 с проектным `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- Stripe **test-mode** API key (и опциональный webhook signing secret) в dev `.env`.
- Для inbound webhook-тестов: Stripe CLI (`stripe listen --forward-to localhost:8004/webhooks/stripe`) или public tunnel.

### Запуск сервиса

```bash
docker compose up -d postgres redis rabbitmq vault-dev otel-collector
make migrate svc=payments
make run svc=payments
```

Сервис биндится на `127.0.0.1:8004`. Все вызовы провайдеров в development идут на provider sandbox / test environments — никаких live keys в `.env`.

### Запуск тестов

```bash
make test svc=payments
make test svc=payments type=e2e
```

End-to-end тесты против Stripe используют `stripe-mock` контейнер (детерминированный) плюс nightly suite против реального Stripe test mode для regression detection.

### Миграции

```bash
make migrate svc=payments
make migrate-rev svc=payments msg="add dunning state"
make migrate-down svc=payments
```

## 6. SLO и SLA

`sportlegion_payments` — **Tier 1** сервис (charge failure во время booking — это money / conversion event). Targets по [docs/quality-targets.ru.md](../docs/quality-targets.ru.md):

- Availability: **99.99%** (matching booking).
- Charge endpoint latency p95: **≤500 ms** (provider latency доминирует; собственный overhead целимся ≤80 ms).
- Webhook processing p95: **≤1 с** от receive до durably persisted event journal.
- RTO: **≤30 секунд**.
- RPO: **0** для charge ledger и webhook journal (synchronous replication, fail-closed на dual-loss по [ADR-0088](../docs/adr/0088-synchronous-replication-postgres.md)).
- Reconciliation drift (provider ledger ↔ наш ledger): **≤0.01%** по daily reconciliation job.

## 7. Cross-references

### Связанные ADR

Payment-домен: [0005](../docs/adr/0005-idempotency-via-sha256-keys.md), [0008](../docs/adr/0008-timing-and-ttl-constants.md), [0009](../docs/adr/0009-pricing-model.md), [0015](../docs/adr/0015-payment-provider-abstraction.md), [0063](../docs/adr/0063-visit-and-membership-pricing.md), [0068](../docs/adr/0068-subscription-billing.md).

Compliance и безопасность: [0021](../docs/adr/0021-compliance-posture.md), [0029](../docs/adr/0029-ai-security-posture.md), [0037](../docs/adr/0037-dependency-security-and-sbom.md), [0038](../docs/adr/0038-secrets-rotation-policy.md), [0039](../docs/adr/0039-web-security-posture.md).

Платформа и инфраструктура: [0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0088](../docs/adr/0088-synchronous-replication-postgres.md).

Межсервисные контракты: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### Системная документация

- [docs/ARCHITECTURE.ru.md](../docs/ARCHITECTURE.ru.md) — runtime-топология и карта сервисов.
- [docs/DESIGN.ru.md](../docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [docs/ROADMAP.ru.md](../docs/ROADMAP.ru.md) — фазированный план поставки.
- [docs/quality-targets.ru.md](../docs/quality-targets.ru.md) — каталог SLO / SLI / SLA.
- [docs/adr/](../docs/adr/) — полный индекс ADR.
