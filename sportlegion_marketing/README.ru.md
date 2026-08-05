# sportlegion_marketing

> Growth-engineering сервис — оркестрация кампаний, audience segmentation, A/B-эксперименты, lifecycle automation, attribution. Девятый сервис платформы.

**Язык:** [English](README.md) · Русский

## 1. Назначение и bounded context

`sportlegion_marketing` — **growth-engineering мозг** платформы. Владеет campaign decisioning — *что* отправить и *кому* и *когда* — и делегирует *как* доставлять в `sportlegion_notifications`. Читает из `sportlegion_warehouse` для аналитических сигналов, которые драйвят сегментацию и атрибуцию. Это девятый сервис платформы, добавлен по [ADR-0107](../docs/adr/0107-marketing-service-bounded-context.md) и отражён в обновлённом [ADR-0071](../docs/adr/0071-service-decomposition-nine-services.md).

Bounded context покрывает:

- **Campaign management.** One-off campaigns, recurring lifecycle messages, event-triggered campaigns. CRUD, scheduling, send orchestration, post-campaign metrics.
- **Audience segmentation.** Параметризованные SQL-запросы против ClickHouse marts в `sportlegion_warehouse`; материализованные cohorts; периодический refresh; on-demand recomputation.
- **A/B экспериментация.** Variant assignment с sticky-by-user persistence; статистическая значимость через `scipy.stats`; multiple-comparison correction (Bonferroni); sequential-testing support.
- **Lifecycle automation.** Декларативный rule engine (YAML rules), драйвится upstream domain events. Примеры: welcome series на `user.registered`, post-booking follow-up на `booking.completed`, re-engagement на неактивности, win-back на `subscription.cancelled`.
- **Attribution.** Acquisition source → first session → conversion → lifetime value path tracking. Поддержка нескольких attribution моделей (last-touch, first-touch, linear, time-decay) по [ADR-0107](../docs/adr/0107-marketing-service-bounded-context.md).
- **Template library.** Версионированные cross-channel templates (email, push, WhatsApp, SMS); rendering coordination делегирован в notifications; variant management для экспериментов.
- **Cross-channel cadence rules.** Декларативные цепочки ("отправь X через push; если no engagement за 24h, отправь через email; если no engagement за 48h, отправь через WhatsApp").
- **Frequency capping.** Per-user max marketing-class messages per period; respects per-user и per-tenant overrides.

Out of scope: реальная доставка (`sportlegion_notifications` handle всё transport'ы), source-of-truth user/booking/payment data (owned соответствующими сервисами), AI-сгенерированный personalised content (`sportlegion_ai` генерирует; этот сервис потребляет).

## 2. Public surface

### REST API

Версионирован под `/api/v1/...`, контракт в `docs/openapi/marketing.yaml`:

- `/api/v1/campaigns/...` — CRUD кампаний, schedule, send, аналитика
- `/api/v1/audiences/...` — определение сегментов, материализация cohorts, list members
- `/api/v1/experiments/...` — A/B test setup, variant assignment, статистические результаты
- `/api/v1/automation/...` — lifecycle rule CRUD
- `/api/v1/templates/...` — template library mgmt (делегирует render в notifications)
- `/api/v1/attribution/...` — conversion path queries

Все endpoints требуют staff JWT или service JWT (по [ADR-0080](../docs/adr/0080-service-to-service-auth.md)) — конечные пользователи не имеют прямого взаимодействия с этим сервисом.

### Публикуемые события

Публикуются в topic exchange `sportlegion.marketing.events`:

- `campaign.scheduled.v1` — новая кампания queued for execution
- `campaign.launched.v1` — campaign send batch initiated
- `campaign.completed.v1` — все sends finished; metrics snapshot stored
- `campaign.dispatch.v1` — actual dispatch event consumed by `sportlegion_notifications` для delivery
- `audience.materialised.v1` — segment refreshed; new member count available
- `experiment.variant_assigned.v1` — пользователь assigned к variant (one-off when first encountered)
- `experiment.concluded.v1` — A/B эксперимент закончен; winner declared (или null on no-significance)
- `automation.rule_triggered.v1` — lifecycle rule fired для пользователя
- `attribution.conversion_attributed.v1` — conversion event recorded with attribution chain

### Потребляемые события

Подписан широко по upstream domains для lifecycle automation triggers:

- Из `sportlegion.booking.events`: `user.registered.v1`, `booking.completed.v1`, `booking.no_show.v1`, `tenant.provisioned.v1`
- Из `sportlegion.payment.events`: `subscription.activated.v1`, `subscription.cancelled.v1`, `payment.failed.v1`
- Из `sportlegion.ai.events`: `ai.recommendation_generated.v1`
- Из `sportlegion.warehouse.events`: `warehouse.feature_view_updated.v1` (refreshes audience materialisation)

Consumer group: `marketing-service-workers` на quorum queues с DLX retry по [ADR-0079](../docs/adr/0079-rabbitmq-topology.md).

### Real-time каналы

Нет. Marketing эмитит события; `sportlegion_realtime` может surface marketing notifications в-app, но сам marketing service не держит WebSocket-соединений.

## 3. Зависимости

### Внутренние зависимости

- **Postgres** — владеет БД `sportlegion_marketing_db` (по [ADR-0072](../docs/adr/0072-database-per-service.md)) для campaigns, audiences (definitions + materialised cohorts), experiments, automation rules, attribution paths, template registry.
- **ClickHouse** (read-only) — analytical marts в `sportlegion_warehouse` по [ADR-0083](../docs/adr/0083-warehouse-star-schema-scd2.md); используется для segmentation queries и attribution computation.
- **Redis (host-local)** — cache для materialised audience counts; experiment variant assignment cache (sticky-by-user); rate-limit counters для campaign send rate.
- **Redis (shared)** — distributed locks на campaign launch, rate-limit tokens.
- **RabbitMQ** — публикует marketing events; потребляет broad subscription из upstream domains (по [ADR-0079](../docs/adr/0079-rabbitmq-topology.md)).
- **HashiCorp Vault** — credentials для ClickHouse, third-party analytics providers (по [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_notifications`** — delivery delegation через HTTP и `campaign.dispatch.v1` events.
- **`sportlegion_booking`** — синхронный HTTP для user profile, contact-channel resolution, tenant configuration lookup.
- **`sportlegion_warehouse`** — read-only HTTP и ClickHouse access для analytical signals.
- **`sportlegion_ai`** (опционально) — content generation для marketing copy variants.

### Внешние зависимости

- **Google Analytics 4** (опционально) — acquisition source signals; интеграция opt-in per tenant через Vault-stored measurement ID + API secret.
- **Mixpanel** (опционально) — product analytics signals; opt-in аналогично.

## 4. Конфигурация

### Переменные окружения

Префикс `SPORTLEGION_MARKETING_`, загружается через `pydantic-settings`. См. [sportlegion_marketing/config.py](config.py) для типизированной схемы. Обязательные:

- `DATABASE_URL`, `DATABASE_READONLY_URL` — Postgres write/read pools.
- `CLICKHOUSE_URL`, `CLICKHOUSE_USERNAME_REF`, `CLICKHOUSE_PASSWORD_REF` — read-only warehouse access.
- `REDIS_LOCAL_URL`, `REDIS_SHARED_URL` — host-local cache и distributed locks.
- `RABBITMQ_URL` — AMQP DSN.
- `NOTIFICATIONS_SERVICE_URL`, `BOOKING_SERVICE_URL`, `WAREHOUSE_SERVICE_URL` — internal HTTP targets.
- `AUTH_JWT_VERIFICATION_KEY_REF`, `AUTH_SERVICE_JWT_SIGNING_KEY_REF` — Vault references.

### Vault paths

- `secret/sportlegion/marketing/clickhouse/credentials` — ClickHouse read-only service account.
- `secret/sportlegion/marketing/jwt/service-signing` — service-JWT signing key.
- `secret/sportlegion/marketing/ga4/{tenant_id}` — per-tenant GA4 credentials (опционально).
- `secret/sportlegion/marketing/mixpanel/{tenant_id}` — per-tenant Mixpanel credentials (опционально).
- `database/creds/marketing-rw`, `database/creds/marketing-ro` — dynamic Postgres credentials.

### Feature flags

Читаются из центрального feature-flag store (по [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Релевантные marketing-флаги: `marketing_lifecycle_automation_enabled`, `marketing_experiments_enabled`, `marketing_attribution_tracking_enabled`, `marketing_audience_materialisation_enabled`, `marketing_external_analytics_sync_enabled`.

## 5. Локальная разработка

### Prerequisites

- Python 3.12 с проектным `uv` virtualenv.
- Docker Compose stack: `postgres`, `clickhouse`, `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- `.env` в корне репо, заполненный из `.env.example`.

### Запуск сервиса

```bash
docker compose up -d postgres clickhouse redis rabbitmq vault-dev otel-collector
make migrate svc=marketing
make run svc=marketing
```

Сервис биндит Uvicorn workers на `127.0.0.1:8009`; Nginx sidecar (по [ADR-0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md)) терминирует TLS в production, но в local dev обходится.

### Запуск тестов

```bash
make test svc=marketing
make test svc=marketing type=e2e
```

End-to-end тесты используют real ClickHouse single-node instance для segmentation queries; experiment statistics tests используют known sample data с deterministic random seed.

### Миграции

```bash
make migrate svc=marketing
make migrate-rev svc=marketing msg="add experiment table"
make migrate-down svc=marketing
```

Миграции следуют safety policy из [ADR-0007](../docs/adr/0007-migration-safety-policy.md): expand-then-contract, никаких destructive changes в одном деплое, RLS-aware.

### Marketing-специфические operator commands

```bash
make marketing-audience-materialise audience=<id>     # Материализация audience cohort
make marketing-experiment-analyse experiment=<id>     # Compute experiment statistics
make marketing-attribution-rebuild window=30d         # Rebuild attribution paths
```

## 6. SLO и SLA

`sportlegion_marketing` — **Tier 2** сервис (его деградация не блокирует transactional flows; campaigns deferred-not-lost). Targets по [docs/quality-targets.ru.md](../docs/quality-targets.ru.md):

- Availability: **99.9%** (≤8.7 часов downtime в год).
- Campaign-API latency p95: **≤500 ms** для CRUD endpoints.
- Audience materialisation latency p95: **≤5 минут** для cohorts < 100k members.
- Lifecycle rule firing latency p95: **≤30 секунд** от event arrival до dispatch event published.
- RTO: **≤2 минуты**.
- RPO: **≤5 минут** для campaign metadata; in-flight campaign state может потребовать replay.

## 7. Cross-references

### Связанные ADR

Marketing-домен: [0107](../docs/adr/0107-marketing-service-bounded-context.md), [0108](../docs/adr/0108-per-region-pricing-policy.md), [0109](../docs/adr/0109-global-sport-catalog.md).

Декомпозиция сервисов: [0001](../docs/adr/0001-record-architecture-decisions.md), [0002](../docs/adr/0002-service-boundaries.md), [0071](../docs/adr/0071-service-decomposition-nine-services.md), [0072](../docs/adr/0072-database-per-service.md).

Compliance и consent: [0021](../docs/adr/0021-compliance-posture.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0095](../docs/adr/0095-trai-dlt-sms-msg91.md), [0097](../docs/adr/0097-universal-18-plus-age-gate.md), [0098](../docs/adr/0098-dpdp-act-compliance-posture.md), [0100](../docs/adr/0100-pii-redaction-presidio.md), [0104](../docs/adr/0104-timezone-handling-invariant.md).

Платформа и инфраструктура: [0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0103](../docs/adr/0103-symmetric-warehouse-distribution.md).

Межсервисные контракты: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

Cross-service interaction: [0083](../docs/adr/0083-warehouse-star-schema-scd2.md) (warehouse marts read), [0093](../docs/adr/0093-india-payment-providers.md) (payment events consumed), [0094](../docs/adr/0094-whatsapp-business-api-bsp.md) (WhatsApp delivery), [0096](../docs/adr/0096-push-notification-fallback.md) (cross-channel cadence), [0106](../docs/adr/0106-membership-freeze-pause.md) (pause-aware lifecycle rules).

### Системная документация

- [docs/ARCHITECTURE.ru.md](../docs/ARCHITECTURE.ru.md) — runtime-топология и карта сервисов.
- [docs/DESIGN.ru.md](../docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [docs/ROADMAP.ru.md](../docs/ROADMAP.ru.md) — фазированный план поставки.
- [docs/quality-targets.ru.md](../docs/quality-targets.ru.md) — каталог SLO / SLI / SLA.
- [docs/marketing/](../docs/marketing/) — стратегические marketing доки (channel matrix, GTM playbook, brand guidelines).
- [docs/adr/](../docs/adr/) — полный индекс ADR.
