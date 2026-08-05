# sportlegion_booking

> Транзакционное ядро платформы — владеет state machine бронирований, каталогом, пользователями, организациями и аутентификацией.

**Язык:** [English](README.md) · Русский

## 1. Назначение и bounded context

`sportlegion_booking` — **транзакционная система записи** платформы. Владеет жизненным циклом каждого бронирования в сети: drop-in сессии, регистрация на групповые занятия и self-led доступ к ресурсам (корты, дорожки, стойки, машины, залы). Это единственный сервис с правом записи в таблицы броней, сессий, классов, ресурсов, пользователей и tenants.

Bounded context покрывает:

- **Жизненный цикл брони.** State machine `requested → confirmed → completed | cancelled | no_show` с конфликт-свободными гарантиями через PostgreSQL `EXCLUDE USING gist` constraints, а не в коде приложения (см. [ADR-0004](../docs/adr/0004-booking-conflict-detection.md)).
- **Владение каталогом.** Сессии, классы, ресурсы, программы и прайсинг живут здесь как source of truth; `sportlegion_search` потребляет денормализованную проекцию через CDC.
- **Identity и аутентификация.** JWT issuance, ротация refresh-токенов, refresh-token blocklist, Argon2id для паролей, per-tenant directory пользователей.
- **Multi-tenancy примитивы.** `tenant_id` в каждой бизнес-строке, политики Postgres Row-Level Security, workflow провижининга tenant'ов.
- **Audit trail.** Append-only audit log, отдельный от interaction log, который ведут `sportlegion_ai` и `sportlegion_bot`.

Out of scope: обработка платежей (`sportlegion_payments`), fan-out уведомлений (`sportlegion_notifications`), поиск по каталогу и admin global search (`sportlegion_search`), real-time push (`sportlegion_realtime`), AI-рекомендации (`sportlegion_ai`), аналитические агрегаты (`sportlegion_warehouse`).

## 2. Public surface

### REST API

Версионирован под `/api/v1/...`, контракт определён в `docs/openapi/booking.yaml` (по [ADR-0070](../docs/adr/0070-inter-service-contracts-openapi.md)). Основные ресурсы:

- `/api/v1/auth/...` — login, refresh, logout, password reset, MFA enrolment.
- `/api/v1/tenants/...` — провижининг tenant, привязка домена, настройки.
- `/api/v1/users/...` — CRUD пользователей, профиль, назначение RBAC-ролей.
- `/api/v1/sessions/...` — расписание сессий, поиск, доступность, drop-in бронирование.
- `/api/v1/classes/...` — групповые занятия, назначение инструктора, регистрации, waitlist.
- `/api/v1/resources/...` — каталог ресурсов (корты, дорожки, стойки), self-led holds.
- `/api/v1/bookings/...` — CRUD броней, отмена, переходы статусов.

Все endpoints требуют либо user JWT, либо service JWT (по [ADR-0080](../docs/adr/0080-service-to-service-auth.md)) и резолвят `tenant_id` из claim'а токена до любого запроса к БД — RLS работает как backstop.

### Публикуемые события

Публикуются в topic exchange `sportlegion.booking.events` со структурированными routing keys по [ADR-0078](../docs/adr/0078-inter-service-event-taxonomy.md):

- `booking.requested.v1` — hold создан, ожидает оплаты.
- `booking.confirmed.v1` — оплата получена, slot заблокирован.
- `booking.cancelled.v1` — пользователем, персоналом или auto-expiry.
- `booking.completed.v1` — settlement после посещения.
- `booking.no_show.v1` — окно посещения истекло без чек-ина.
- `session.scheduled.v1`, `session.cancelled.v1`, `session.rescheduled.v1`.
- `class.scheduled.v1`, `class.cancelled.v1`, `class.capacity_changed.v1`.
- `user.registered.v1`, `user.profile_updated.v1`, `user.deleted.v1`.
- `tenant.provisioned.v1`, `tenant.suspended.v1`.

Schema registry по [ADR-0078](../docs/adr/0078-inter-service-event-taxonomy.md); breaking changes требуют новой major-версии в routing key.

### Потребляемые события

Подписан на topic exchanges upstream-доменов:

- Из `sportlegion.payment.events`: `payment.completed.v1` (переводит бронь в confirmed), `payment.failed.v1` (освобождает hold), `payment.refunded.v1` (переводит бронь в cancelled).
- Из `sportlegion.ai.events`: `ai.recommendation_accepted.v1` (запускает auto-booking flow, если пользователь это разрешил).

Consumer group: `booking-service-workers` на quorum queues с DLX retry по [ADR-0079](../docs/adr/0079-rabbitmq-topology.md).

### Real-time каналы

Прямых нет. `sportlegion_booking` не держит WebSocket-соединений; live availability и live class rosters выводятся из event stream сервисом `sportlegion_realtime`.

## 3. Зависимости

### Внутренние зависимости

- **Postgres** — владеет БД `sportlegion_booking_db` в общем Patroni HA-кластере (по [ADR-0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [ADR-0072](../docs/adr/0072-database-per-service.md)). Достукивается до кластера через локальный HAProxy DB-front; PgBouncer pool со-локален с каждым Postgres-хостом.
- **Redis (host-local)** — кэширует read-heavy availability projections и RAG-shared cache (по [ADR-0031](../docs/adr/0031-active-active-application-deployment.md)).
- **Redis (shared)** — refresh-token blocklist, FSM state для multi-step потоков, distributed rate limit.
- **RabbitMQ** — публикует booking-события (через релей transactional outbox) и потребляет payment/AI-события на едином кластере, растянутом на все три хоста (по [ADR-0017](../docs/adr/0017-rabbitmq-event-bus.md), [ADR-0079](../docs/adr/0079-rabbitmq-topology.md)).
- **Object storage (MinIO/S3)** — waivers, certificates, фото профилей (по [ADR-0045](../docs/adr/0045-object-storage-minio.md)).
- **HashiCorp Vault** — секреты и dynamic Postgres credentials (по [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **OpenTelemetry Collector** — traces, metrics, logs (по [ADR-0018](../docs/adr/0018-opentelemetry-collector.md)).

### Внешние зависимости

Прямых нет. Вызовы платёжных провайдеров идут через `sportlegion_payments`; messenger delivery — через `sportlegion_notifications` и `sportlegion_bot`.

## 4. Конфигурация

### Переменные окружения

Префикс `SPORTLEGION_BOOKING_`, загружается через `pydantic-settings` сначала из environment, затем из `.env` (только для local dev). См. [sportlegion_booking/config.py](config.py) для типизированной схемы. Обязательные:

- `DATABASE_URL`, `DATABASE_READONLY_URL` — Postgres write/read pools через локальный HAProxy.
- `REDIS_LOCAL_URL`, `REDIS_SHARED_URL` — host-local и cross-origin Redis.
- `RABBITMQ_URL` — AMQP DSN к host-local RabbitMQ-ноде.
- `AUTH_JWT_SIGNING_KEY_REF`, `AUTH_JWT_VERIFICATION_KEY_REF` — Vault references, никогда не сам ключевой материал.
- `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_ACCESS_KEY_REF`, `OBJECT_STORAGE_SECRET_KEY_REF` — доступ к MinIO/S3.

### Vault paths

- `secret/sportlegion/booking/jwt/signing` — текущий и overlap-window signing keys.
- `secret/sportlegion/booking/object-storage` — MinIO access key pair.
- `database/creds/booking-rw`, `database/creds/booking-ro` — dynamic Postgres credentials, выдаваемые Vault Database secret engine.

### Feature flags

Читаются из центрального feature-flag store (по [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Релевантные booking-флаги: `booking_v2_state_machine`, `waitlist_enabled`, `class_capacity_overbooking`, `auto_recommendation_booking`. Полный inventory в [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md).

## 5. Локальная разработка

### Prerequisites

- Python 3.12 с проектным `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `minio`, `vault-dev`, `otel-collector`.
- `.env` в корне репо, заполненный из `.env.example`.

### Запуск сервиса

```bash
docker compose up -d postgres redis rabbitmq minio vault-dev otel-collector
make migrate svc=booking
make run svc=booking
```

Сервис биндит Uvicorn workers на `127.0.0.1:8001`; Nginx sidecar (по [ADR-0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md)) терминирует TLS в production, но в local dev обходится.

### Запуск тестов

```bash
make test svc=booking
make test svc=booking type=e2e
```

Тесты предполагают реальный Postgres — без SQLite, без mock'ов БД — по проектной конвенции.

### Миграции

```bash
make migrate svc=booking
make migrate-rev svc=booking msg="add foo"
make migrate-down svc=booking
```

Миграции следуют safety policy из [ADR-0007](../docs/adr/0007-migration-safety-policy.md): expand-then-contract, никаких destructive changes в одном деплое, RLS-aware.

## 6. SLO и SLA

`sportlegion_booking` — **Tier 1** сервис. Targets по [docs/quality-targets.ru.md](../docs/quality-targets.ru.md):

- Availability: **99.99%** (≤52 минут downtime в год).
- Latency p50/p95/p99: **30 ms / 80 ms / 200 ms** для read paths; **80 ms / 200 ms / 500 ms** для write paths.
- RTO: **≤30 секунд** (Patroni failover).
- RPO: **0** (synchronous replication, fail-closed на dual-loss по [ADR-0088](../docs/adr/0088-synchronous-replication-postgres.md)).
- Error budget: **0.01%** в месяц; burn-rate alerts на окнах 1 ч / 6 ч по [ADR-0032](../docs/adr/0032-slo-and-error-budget-policy.md).

## 7. Cross-references

### Связанные ADR

Booking-домен: [0001](../docs/adr/0001-record-architecture-decisions.md), [0002](../docs/adr/0002-service-boundaries.md), [0003](../docs/adr/0003-timestamp-range-slot-model.md), [0004](../docs/adr/0004-booking-conflict-detection.md), [0005](../docs/adr/0005-idempotency-via-sha256-keys.md), [0008](../docs/adr/0008-timing-and-ttl-constants.md), [0009](../docs/adr/0009-pricing-model.md), [0061](../docs/adr/0061-sport-catalog.md), [0062](../docs/adr/0062-session-formats.md), [0066](../docs/adr/0066-class-capacity-waitlist-skill-levels.md), [0067](../docs/adr/0067-equipment-and-resource-booking.md).

Multi-tenancy и безопасность: [0014](../docs/adr/0014-auth-jwt-rotation.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0074](../docs/adr/0074-soft-delete-pattern.md), [0075](../docs/adr/0075-row-level-security.md).

Платформа и инфраструктура: [0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [0020](../docs/adr/0020-uuid-v7-primary-keys.md), [0031](../docs/adr/0031-active-active-application-deployment.md), [0072](../docs/adr/0072-database-per-service.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0088](../docs/adr/0088-synchronous-replication-postgres.md).

Межсервисные контракты: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### Системная документация

- [docs/ARCHITECTURE.ru.md](../docs/ARCHITECTURE.ru.md) — runtime-топология и карта сервисов.
- [docs/DESIGN.ru.md](../docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [docs/ROADMAP.ru.md](../docs/ROADMAP.ru.md) — фазированный план поставки.
- [docs/quality-targets.ru.md](../docs/quality-targets.ru.md) — каталог SLO / SLI / SLA.
- [docs/adr/](../docs/adr/) — полный индекс ADR.
