# sportlegion_realtime

> Live push surface — WebSocket / SSE для live availability, live class rosters, live admin dashboards.

**Язык:** [English](README.md) · Русский

## 1. Назначение и bounded context

`sportlegion_realtime` — **live push surface** платформы. Поддерживает long-lived WebSocket и Server-Sent Event соединения с клиентами (web, mobile, admin dashboards) и пушит события из внутреннего event stream платформы по мере их появления, с sub-second end-to-end latency.

Bounded context покрывает:

- **Live availability.** Когда slot забирается / освобождается в `sportlegion_booking`, каждый подключённый клиент, смотрящий этот ресурс, видит обновление счётчика без поллинга.
- **Live class rosters.** Во время check-in окон инструкторы видят, как attendees переключаются с `registered` на `checked_in` мгновенно.
- **Live admin dashboards.** Operations staff видят KPIs (текущие брони, выручка за день, class fill rates), обновляющиеся в реальном времени без page refresh.
- **Live AI streaming.** SSE-форвардинг token streams от `sportlegion_ai` для chat surfaces, которые не общаются с AI-сервисом напрямую.
- **Connection management.** Per-tenant scoping соединений, JWT-based auth на connect, heartbeats, idle disconnection, sticky-session-friendly horizontal scale.

Out of scope: бизнес-логика (полностью приходит из upstream-событий), персистентность (Redis — best-effort working memory; ничто здесь не source of truth), outbound push на mobile (`sportlegion_notifications` владеет интеграциями push-провайдеров).

## 2. Public surface

### REST API

Минимальный — только вспомогательные endpoints, контракт в `docs/openapi/realtime.yaml`:

- `/api/v1/realtime/health` — readiness и liveness для load balancers.
- `/api/v1/realtime/connections/{tenant_id}/count` — operator visibility в connection counts (требует staff JWT).

### Публикуемые события

Публикуются в topic exchange `sportlegion.realtime.events`:

- `realtime.connection_opened.v1` — для аналитики; sampled, не 1:1.
- `realtime.connection_closed.v1` — для аналитики; sampled.
- `realtime.delivery_lag_breached.v1` — operator alert когда push latency пробивает SLO.

### Потребляемые события

Подписан широко на event streams каждого upstream-сервиса для fan-out на подключённых клиентов:

- Из `sportlegion.booking.events`: `booking.requested.v1`, `booking.confirmed.v1`, `booking.cancelled.v1`, `class.capacity_changed.v1`, `session.rescheduled.v1`.
- Из `sportlegion.payment.events`: `payment.completed.v1` (драйвит "payment received" toast в booking flow).
- Из `sportlegion.ai.events`: `ai.recommendation_generated.v1` (proactive recommendations доставляются live).
- Из `sportlegion.warehouse.events`: `warehouse.feature_view_updated.v1` (рефрешит admin dashboard counters).

Realtime-сервис **не** персистит эти события; маршрутизирует их по `(tenant_id, channel, subscription_filter)` на текущие подключённые сокеты и дропает после доставки.

### Real-time каналы

Главная public surface сервиса:

- **WebSocket** на `wss://realtime.<region>.sportlegion.com/ws` — bidirectional channel с subprotocol-negotiated message envelope.
- **Server-Sent Events** на `https://realtime.<region>.sportlegion.com/sse/{channel}` — server-push only; используется там, где WS недоступен или избыточен.

Connect-time auth: JWT в `Sec-WebSocket-Protocol` header (или `Authorization` query string для SSE), `tenant_id` резолвится из claim'а токена. Channel subscription messages ссылаются на логические каналы (e.g. `availability:resource:{resource_id}`, `class:roster:{class_id}`, `admin:kpi:bookings`).

## 3. Зависимости

### Внутренние зависимости

- **Redis (shared)** — connection registry (какой connection ID на каком хосте, subscription set per connection), pub/sub fan-out между инстансами realtime-сервиса.
- **RabbitMQ** — потребляет события из каждого upstream-домена.
- **HashiCorp Vault** — JWT verification key (read-only), TLS material (по [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — синхронный HTTP для JWT verification fallback и tenant validation на connect (агрессивно кэшируется).

### Внешние зависимости

Нет. Browser / mobile клиенты подключаются напрямую через edge (Cloudflare → Nginx sidecar → realtime worker process).

## 4. Конфигурация

### Переменные окружения

Префикс `SPORTLEGION_REALTIME_`, см. [sportlegion_realtime/config.py](config.py) для типизированной схемы. Обязательные:

- `REDIS_SHARED_URL` — connection registry и pub/sub.
- `RABBITMQ_URL` — AMQP DSN.
- `BOOKING_SERVICE_URL` — internal HTTP target для tenant validation.
- `AUTH_JWT_VERIFICATION_KEY_REF` — Vault reference (зеркало verification key set из booking-сервиса).
- `WS_MAX_CONNECTIONS_PER_WORKER` — per-process socket budget (default — 10 000 на воркер).
- `WS_HEARTBEAT_INTERVAL_SECONDS`, `WS_IDLE_TIMEOUT_SECONDS` — keepalive tuning.

Сервис **не** владеет Postgres БД — реляционного state нет.

### Vault paths

- `secret/sportlegion/realtime/jwt/verification` — JWT verification key set (current + overlap window).
- `secret/sportlegion/realtime/tls` — TLS material, если терминируем TLS на воркере (в production его терминирует Nginx sidecar).
- Dynamic Postgres credentials нет — у realtime-сервиса нет БД.

### Feature flags

Читаются из центрального feature-flag store (по [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Релевантные realtime-флаги: `live_availability_enabled`, `live_class_roster_enabled`, `live_admin_dashboard_enabled`, `ai_token_streaming_enabled`, `sse_fallback_enabled`.

## 5. Локальная разработка

### Prerequisites

- Python 3.12 с проектным `uv` virtualenv.
- Docker Compose stack: `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- `wscat` или browser DevTools для ручной WebSocket-инспекции.

### Запуск сервиса

```bash
docker compose up -d redis rabbitmq vault-dev otel-collector
make run svc=realtime
```

Сервис биндит Uvicorn workers на `127.0.0.1:8007`. Пример WebSocket-коннекта:

```bash
wscat -c ws://localhost:8007/ws -H "Sec-WebSocket-Protocol: bearer.${JWT}"
```

### Запуск тестов

```bash
make test svc=realtime
make test svc=realtime type=e2e
```

End-to-end тесты открывают реальные WebSocket-соединения против running-сервиса, публикуют синтетические события в RabbitMQ и ассертят push-доставку внутри SLO.

### Миграции

Миграций для этого сервиса **нет**. State живёт в Redis (working memory) и connection memory; rebuild на restart приемлем.

## 6. SLO и SLA

`sportlegion_realtime` — **Tier 2** сервис (его деградация заставляет клиентов фолбэчиться на polling против booking endpoints). Targets по [docs/quality-targets.ru.md](../docs/quality-targets.ru.md):

- Availability: **99.9%**.
- Push latency p95 (прибытие события на broker → message отправлен в сокет): **≤200 ms**.
- WebSocket connect handshake p95: **≤150 ms** (без TLS).
- Sustained connections per host: **≥30 000** на документированном worker count (по [ADR-0086](../docs/adr/0086-capacity-planning-baseline.md)).
- RTO: **≤2 минуты**.
- RPO: не применимо; in-flight сообщения могут дропнуться на worker crash, клиенты reconnect и пересинкают через REST.

## 7. Cross-references

### Связанные ADR

Realtime-паттерны: [0008](../docs/adr/0008-timing-and-ttl-constants.md), [0017](../docs/adr/0017-rabbitmq-event-bus.md).

Платформа и инфраструктура: [0031](../docs/adr/0031-active-active-application-deployment.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0086](../docs/adr/0086-capacity-planning-baseline.md), [0089](../docs/adr/0089-wireguard-mesh-network.md), [0090](../docs/adr/0090-edge-load-balancing-nginx-haproxy.md).

Межсервисные контракты: [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### Системная документация

- [docs/ARCHITECTURE.ru.md](../docs/ARCHITECTURE.ru.md) — runtime-топология и карта сервисов.
- [docs/DESIGN.ru.md](../docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [docs/ROADMAP.ru.md](../docs/ROADMAP.ru.md) — фазированный план поставки.
- [docs/quality-targets.ru.md](../docs/quality-targets.ru.md) — каталог SLO / SLI / SLA.
- [docs/adr/](../docs/adr/) — полный индекс ADR.
