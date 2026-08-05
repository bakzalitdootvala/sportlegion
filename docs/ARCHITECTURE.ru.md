# Архитектура

**Язык:** [English](ARCHITECTURE.md) · Русский

> Высокоуровневая карта рантайм-компонентов SportLegion и того, как они общаются, — рантайм-половина **эталонной архитектуры мультирегиональной multi-tenant SaaS-платформы**. Причины отдельных решений — в [Architecture Decision Records](adr/). Подробный разбор доменной модели и потоков данных — в [DESIGN](DESIGN.ru.md). Почему развёртывание — это три континента по одной машине на каждом, — в [README §Ограничения выбраны, а не унаследованы](../README.ru.md#ограничения-выбраны-а-не-унаследованы).

## Системная диаграмма

```mermaid
flowchart TB
    subgraph Клиенты
        TG[Пользователи Telegram]
        KK[WhatsApp Business / Messenger / iMessage<br/>согласно ADR-0057]
        WEB[Веб-фронтенд<br/>будущее]
    end

    subgraph Edge
        CF[Cloudflare<br/>WAF, DNS, TLS, Geo-LB, Zero-Trust Access]
    end

    subgraph "Сервисы SportLegion"
        BOT[sportlegion_bot<br/>aiogram]
        API[sportlegion_booking<br/>FastAPI]
        AI[sportlegion_ai<br/>LangChain + LangGraph]
        PAY[sportlegion_payments<br/>FastAPI + Stripe/Razorpay/Cashfree]
        NOT[sportlegion_notifications<br/>FastAPI + FCM/APNs/SendGrid/Twilio/WhatsApp Business]
        SRC[sportlegion_search<br/>FastAPI + ElasticSearch]
        RT[sportlegion_realtime<br/>WebSocket / SSE]
        WH[sportlegion_warehouse<br/>Debezium + dbt + Airflow]
        MKT[sportlegion_marketing<br/>FastAPI + ClickHouse read + scipy]
    end

    subgraph "Postgres-кластер (Patroni HA)"
        PGB[(booking_db)]
        PGP[(payments_db)]
        PGN[(notifications_db)]
        PGS[(search_db)]
        PGW[(warehouse_metadata_db)]
        PGM[(marketing_db)]
        PGR[(realtime_db<br/>опционально)]
    end

    subgraph "Прочие хранилища"
        RD[(Redis 7<br/>FSM, JWT-кеш, rate limits)]
        QD[(Qdrant<br/>vector store)]
        CH[(ClickHouse<br/>raw → staging → marts)]
        ES[(ElasticSearch<br/>per-tenant search indexes)]
        S3[(MinIO / S3<br/>загрузки, бэкапы)]
        VAULT[(HashiCorp Vault<br/>secrets, PKI, transit)]
    end

    subgraph "Event bus"
        MQ{{RabbitMQ<br/>один кластер на 3 хоста<br/>quorum queues}}
    end

    subgraph Внешние
        TGAPI[Telegram API]
        OAI[OpenAI / Anthropic / Google<br/>DeepSeek / xAI / Sarvam]
        STRIPE[Stripe / Razorpay / Cashfree]
        WEAR[Strava / Garmin / WHOOP / Polar]
        FCM[FCM / APNs / SendGrid / Twilio]
    end

    TG -->|updates| TGAPI
    TGAPI -->|webhook| CF
    KK -->|webhook| CF
    WEB -->|HTTPS| CF
    CF -->|HTTPS + JWT| BOT
    CF -->|HTTPS + JWT| API
    CF -->|HTTPS + JWT| AI
    CF -->|HTTPS + JWT| PAY
    CF -->|HTTPS + JWT| NOT
    CF -->|HTTPS + JWT| SRC
    CF -->|HTTPS + staff JWT| MKT
    CF -->|WSS / SSE| RT

    BOT -->|HTTPS + user JWT| API
    BOT -->|HTTPS + user JWT| AI
    AI -->|HTTPS + service JWT| API
    PAY -->|HTTPS + service JWT| API
    RT -->|HTTPS + service JWT| API
    NOT -->|HTTPS + service JWT| API
    SRC -->|HTTPS + service JWT| API
    MKT -->|HTTPS + service JWT| API
    MKT -->|HTTPS + service JWT| NOT
    MKT -->|HTTPS + service JWT| WH

    API --> PGB
    PAY --> PGP
    NOT --> PGN
    SRC --> PGS
    WH --> PGW
    MKT --> PGM
    RT -.опционально.-> PGR

    BOT --> RD
    AI --> RD
    RT --> RD
    MKT --> RD

    AI --> QD
    AI --> S3
    API --> S3

    AI --> OAI
    PAY --> STRIPE
    NOT --> FCM
    API --> WEAR

    API <-->|publish/consume| MQ
    PAY <-->|publish/consume| MQ
    NOT <-->|consume| MQ
    AI <-->|publish/consume| MQ
    SRC <-->|consume| MQ
    RT <-->|consume| MQ
    WH <-->|consume| MQ
    MKT <-->|publish/consume| MQ
    BOT -->|publish| MQ

    PGB -.CDC.-> WH
    PGP -.CDC.-> WH
    PGN -.CDC.-> WH
    PGS -.CDC.-> WH
    WH --> CH
    MKT -.read-only marts.-> CH

    API --> VAULT
    PAY --> VAULT
    NOT --> VAULT
    SRC --> VAULT
    WH --> VAULT
    RT --> VAULT
    AI --> VAULT
    BOT --> VAULT
    MKT --> VAULT
```

## Сервисы

Девять кооперирующих сервисов согласно [ADR-0071](adr/0071-service-decomposition-nine-services.md); девятый (`sportlegion_marketing`) добавлен согласно [ADR-0107](adr/0107-marketing-service-bounded-context.md). Каждый владеет одним bounded context'ом, своей БД (согласно [ADR-0072](adr/0072-database-per-service.md)) и своим жизненным циклом деплоя. Межсервисное взаимодействие — HTTP-only для синхронных вызовов (согласно [ADR-0002](adr/0002-service-boundaries.md)) и RabbitMQ-only для асинхронных событий (согласно [ADR-0078](adr/0078-inter-service-event-taxonomy.md)).

### `sportlegion_booking`

Транзакционное ядро. Владеет канонической схемой пользователей / каталога / бронирований, state machine бронирований, расчётом доступности, аутентификацией, RBAC и tenant lifecycle.

- **Стек:** FastAPI, SQLAlchemy 2.0 async, Alembic, Celery, argon2-cffi, PyJWT, slowapi, hvac (Vault-клиент).
- **БД:** `sportlegion_booking_db` согласно [ADR-0072](adr/0072-database-per-service.md). Multi-tenant через `tenant_id` в каждой бизнес-таблице плюс Postgres RLS согласно [ADR-0075](adr/0075-row-level-security.md).
- **Trust boundary:** каждый входящий запрос аутентифицируется (JWT) и авторизуется (scope check). Внутренние клиенты (другие сервисы с service-identity JWT согласно [ADR-0080](adr/0080-service-to-service-auth.md)) проходят то же middleware, что и внешние клиенты — без привилегированных back-channel.

### `sportlegion_bot`

Multi-messenger conversation layer. Telegram сначала согласно [ADR-0047](adr/0047-telegram-webhook-ingress.md); Адаптеры WhatsApp Business (через BSP Gupshup) / Facebook Messenger / iMessage согласно [ADR-0057](adr/0057-multi-messenger-ingress.md), который исключает LINE и Viber как carrying cost без покрытия в наших гео. Stateless-клиент `sportlegion_booking` и `sportlegion_ai`; не владеет Postgres-таблицами.

- **Стек:** aiogram 3, httpx, Redis (FSM-стейт + JWT-кеш), structlog, hvac.
- **Auth:** обменивает данные мессенджер-логина на пару JWT (например, `POST /v1/auth/telegram`); кеширует access-токен в Redis по ключу `(provider, external_user_id)` и прозрачно рефрешит при 401.
- **Scaling profile:** webhook-driven; throughput следует за темпом мессенджер-апдейтов. Горизонтальное масштабирование = больше воркеров за единым webhook endpoint.

### `sportlegion_ai`

RAG-ассистент, отвечающий на вопросы об услугах, подготовке, противопоказаниях и восстановлении, с three-agent pipeline согласно [ADR-0028](adr/0028-multi-agent-role-decomposition.md) (Retrieval / Synthesis / Safety). Ходит в `sportlegion_booking` через read-only tools согласно [ADR-0026](adr/0026-tool-calling-scope-and-injection-defense.md) и AI Skills согласно [ADR-0052](adr/0052-ai-skills-above-tools.md).

- **Стек:** FastAPI, LangChain, LangGraph, Qdrant client, клиенты чат-провайдеров (OpenAI / Anthropic / Google / DeepSeek / xAI / Sarvam по [ADR-0024](adr/0024-multi-provider-chat-model-router.md), [ADR-0101](adr/0101-multi-region-llm-routing-sarvam.md)), клиент Cohere только для реранкинга ([ADR-0043](adr/0043-reranker-cohere-with-bge-fallback.md)), structlog, pybreaker, hvac.
- **Pipeline:** RAG-флоу — это LangGraph `StateGraph` согласно [ADR-0016](adr/0016-rag-as-langgraph-stategraph.md): intent router → retriever с фильтрацией по домену → cross-encoder reranker → grounding check → answer generator → safety filter.
- **Устойчивость:** вызовы OpenAI / Qdrant обёрнуты в circuit breaker с явными таймаутами; отказы грациозно деградируют в canned-сообщение, а не подвешивают вызывающую сторону.
- **Хранилища:** Qdrant vector index + S3 для исходных документов. Никогда не читает Postgres напрямую.

### `sportlegion_payments`

Интеграция платёжных провайдеров, выделенная из booking согласно [ADR-0071](adr/0071-service-decomposition-nine-services.md), чтобы держать PCI-DSS-relevant код в более узком compliance-scope. Subscription lifecycle, обработка webhooks, reconciliation-задачи, идемпотентные ретраи.

- **Стек:** FastAPI, SQLAlchemy 2.0 async, Alembic, Stripe SDK, Razorpay / Cashfree stubs, aio-pika, hvac.
- **БД:** `sportlegion_payments_db`. Append-only лог payment-intent'ов; таблица subscriptions; webhook idempotency-таблица.
- **Provider abstraction** согласно [ADR-0015](adr/0015-payment-provider-abstraction.md) (Protocol-typed) и [ADR-0068](adr/0068-subscription-billing.md) (subscription).
- **Inbound webhooks:** signature-verified per provider; idempotency keys согласно [ADR-0005](adr/0005-idempotency-via-sha256-keys.md).

### `sportlegion_notifications`

Fan-out delivery. Подписывается на события из RabbitMQ (`booking.events`, `payment.events`, `subscription.events`, `wearable.events`, `human.handoff.requested`), собирает уведомления per-channel, отправляет через per-platform SDK.

- **Стек:** FastAPI, SQLAlchemy 2.0 async, Alembic, Jinja2 (шаблоны), firebase-admin, twilio, sendgrid, provider-клиент WhatsApp Business, MSG91 (SMS в IN), Exotel (голос), aio-pika, hvac.
- **БД:** `sportlegion_notifications_db`. Реестр шаблонов, состояние доставки, лог bounce'ов, реестр opt-out'ов. Append-only delivery log.
- **Per-platform messaging-window enforcement** (Messenger 24h, WhatsApp Business-шаблоны, iMessage user-initiated) согласно [ADR-0057](adr/0057-multi-messenger-ingress.md).

### `sportlegion_search`

Поиск по каталогу и admin global search. Основной бэкенд — ElasticSearch согласно [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md); Postgres FTS (`pg_trgm` + `tsvector`) остаётся только аварийным fallback'ом, когда кластер недоступен.

- **Стек:** FastAPI, SQLAlchemy 2.0 async, Alembic, aio-pika, hvac.
- **БД:** `sportlegion_search_db`. Search-индексы (денормализованные проекции каталожных сущностей), facet-кеши, search analytics.
- **Indexing:** потребляет domain-события из RabbitMQ для синхронизации индексов. Periodic full-rebuild задачи оркеструются Airflow.

### `sportlegion_realtime`

WebSocket / SSE сервер для live-апдейтов: live availability, live class rosters, live admin dashboards. Long-lived connections; подписывается на события; HTTP-fetch'ит initial state из booking при connect.

- **Стек:** FastAPI, websockets, aio-pika, redis, httpx, PyJWT, hvac.
- **БД:** в основном stateless; Redis pub/sub для in-process fanout. Опциональный `sportlegion_realtime_db` если persistent-connection-registry окажется нужен.
- **Connection auth:** WebSocket / SSE upgrade требует валидный JWT в `Authorization` header (или query-параметре для браузеров, блокирующих headers на WS).

### `sportlegion_warehouse`

Data-платформа. Debezium-консьюмеры тянут CDC из каждой application-БД; ClickHouse как аналитический store; dbt для трансформаций; Airflow для оркестрации; reverse-ETL пайплайны, пушащие warehouse-derived данные обратно в операционные сервисы через их HTTP API.

- **Стек:** clickhouse-connect, dbt-core, dbt-clickhouse, Apache Airflow (CeleryExecutor), great-expectations, FastAPI (operational endpoints), aio-pika, hvac.
- **Слои** согласно [ADR-0082](adr/0082-warehouse-data-layers.md): `raw` → `staging` → `intermediate?` → `marts` (каждый — отдельная ClickHouse-database).
- **Star schema с SCD Type 2** согласно [ADR-0083](adr/0083-warehouse-star-schema-scd2.md).
- **dbt-проект** согласно [ADR-0084](adr/0084-dbt-warehouse-transformations.md): `sportlegion_warehouse/dbt/` с моделями / снапшотами / тестами / макросами / seeds.
- **Airflow DAG'и** согласно [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md): transformation, reverse-ETL, reconciliation, ML, operational категории. Метаданные в `sportlegion_warehouse_metadata_db`.

### `sportlegion_marketing`

Growth-engineering сервис, добавленный девятым согласно [ADR-0107](adr/0107-marketing-service-bounded-context.md). Владеет campaign decisioning — *что* отправить, *кому*, *когда* — и полностью делегирует *как доставить* в `sportlegion_notifications`. Только staff-facing и service-facing; конечные пользователи в него не ходят.

- **Стек:** FastAPI, SQLAlchemy 2.0 async, Alembic, clickhouse-connect (read-only), scipy (значимость A/B), aio-pika, hvac.
- **БД:** `sportlegion_marketing_db`. Кампании, определения аудиторий плюс материализованные когорты, эксперименты и назначения вариантов, правила lifecycle-автоматизации, attribution paths, реестр шаблонов.
- **Аналитические чтения:** ClickHouse-марты, которыми владеет `sportlegion_warehouse`, согласно [ADR-0083](adr/0083-warehouse-star-schema-scd2.md), read-only — запросы сегментации и атрибуции. OPA-политика в `ops/security/policies/service_to_service.rego` разрешает `marketing → warehouse` только GET.
- **Делегирование доставки:** публикует `campaign.dispatch.v1`, который потребляет `sportlegion_notifications`. Сам не трогает ни один transport SDK. Frequency capping и quiet hours решаются здесь; per-channel messaging windows остаются в notifications.
- **Экспериментирование:** sticky-by-user назначение вариантов, значимость через `scipy.stats` с поправкой Бонферрони на множественные сравнения.

## Хранилища

Каждое хранилище владеет ровно одной ответственностью. Согласно [ADR-0072](adr/0072-database-per-service.md) сервисы изолированы на границе БД.

| Хранилище | Владелец | Назначение |
| --- | --- | --- |
| `sportlegion_booking_db` (Postgres) | `sportlegion_booking` | Пользователи, локации, услуги, тренеры, брони, audit, tenant lifecycle. Multi-tenant через `tenant_id` + RLS согласно [ADR-0075](adr/0075-row-level-security.md). |
| `sportlegion_payments_db` (Postgres) | `sportlegion_payments` | Payment intents (append-only), subscriptions, webhook idempotency, reconciliation state. |
| `sportlegion_notifications_db` (Postgres) | `sportlegion_notifications` | Реестр шаблонов, лог доставки (append-only), лог bounce'ов, реестр opt-out'ов. |
| `sportlegion_search_db` (Postgres) | `sportlegion_search` | Search-индексы, facet-кеши, search analytics. |
| `sportlegion_warehouse_metadata_db` (Postgres) | `sportlegion_warehouse` | Метаданные Airflow, dbt run artefacts, lineage records. |
| `sportlegion_marketing_db` (Postgres) | `sportlegion_marketing` | Кампании, определения аудиторий и материализованные когорты, эксперименты, automation rules, attribution paths, реестр шаблонов. Согласно [ADR-0107](adr/0107-marketing-service-bounded-context.md). |
| `sportlegion_realtime_db` (Postgres, опционально) | `sportlegion_realtime` | Connection registry — только если persistent state окажется нужен. По умолчанию — Redis-only. |
| Redis 7 (cluster) | общий | Ephemeral-стейт: FSM бота, JWT-кеш, rate-limit-счётчики, pub/sub для realtime fanout, idempotency-key cache. |
| RabbitMQ 3.13 (один кластер, по ноде на хост) | общий | Event bus и Celery / Airflow task broker. Quorum queues, DLX + retry exchanges с TTL-backoff. Согласно [ADR-0079](adr/0079-rabbitmq-topology.md). |
| Qdrant | `sportlegion_ai` | Векторные эмбеддинги — per-tenant collections согласно [ADR-0073](adr/0073-multi-tenancy-organization.md). |
| ClickHouse | `sportlegion_warehouse` | Аналитический store: `raw` / `staging` / `intermediate` / `marts` databases согласно [ADR-0082](adr/0082-warehouse-data-layers.md). |
| ElasticSearch | `sportlegion_search` | Primary search backend согласно [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md); 3-node cluster, per-tenant индексы (`sportlegion-{entity}-{tenant_id}`), per-locale analyzers. Postgres FTS остаётся как legacy emergency fallback. |
| MinIO (S3) | `sportlegion_booking` (write), `sportlegion_ai` (read) | Object store для загруженных документов, user data exports, аватаров, off-node бэкапов. Per-tenant prefix isolation. |
| HashiCorp Vault | platform | Секреты, PKI для inter-host mTLS, Transit engine для column encryption согласно [ADR-0077](adr/0077-secrets-management-vault.md). |

Все persistent stores используют **per-host RAID 1 disk-level mirroring** согласно [ADR-0091](adr/0091-disk-reliability-raid1.md), **synchronous Postgres replication** согласно [ADR-0088](adr/0088-synchronous-replication-postgres.md), и **WireGuard-encrypted transport** для cross-host трафика согласно [ADR-0089](adr/0089-wireguard-mesh-network.md).

Ни один сервис не имеет прямого доступа к чужой БД. Владение схемой — у одного сервиса. Cross-service обмен данными — через HTTP API или RabbitMQ-события.

### Event bus

`RabbitMQ` разносит domain-события между сервисами согласно taxonomy в [ADR-0078](adr/0078-inter-service-event-taxonomy.md): per-domain topic exchanges (`booking.events`, `payment.events`, `notification.events` и т.д.), структурированные routing keys (`<domain>.<entity>.<action>.<tenant_id>.<location_id>`), versioned JSON envelopes с `event_id` / `correlation_id` / `causation_id`.

Топология кластера согласно [ADR-0079](adr/0079-rabbitmq-topology.md): **один кластер, три ноды, по одной на хост** — quorum queues с тремя членами, поэтому потеря любого одного хоста не останавливает шину. DLX с TTL-backoff retry queues (5min → 1h → 24h → DLQ). Публикация идёт через **transactional outbox**: строка события пишется в той же транзакции, что и доменная запись, а релей публикует её с publisher confirms.

Событие `booking.confirmed` фанаутится в notifications (собирает SMS/push), warehouse (записывает факт), search (обновляет индексы при необходимости), realtime (обновляет live-class-roster). Ни один из этих сервисов не знает о других — pure decoupled fan-out.

## Паттерны коммуникации

Каждый flow мэтчится транспортом, выбранным под конкретные гарантии, а не универсальным дефолтом.

- **Клиент → API (request/response):** HTTPS с JWT access-токеном в `Authorization: Bearer <token>`. Refresh-токены — HTTP-only cookie для веба, opaque-строки в Redis для бота.
- **Клиент ← API (server push):** Server-Sent Events на избранных endpoint'ах (статус AI-ingestion, streaming LLM-ответы, admin dashboard live-события). Long-lived двусторонние потоки идут в `sportlegion_realtime` через WebSocket.
- **Service-to-service синхронные:** HTTPS с service-identity JWT согласно [ADR-0080](adr/0080-service-to-service-auth.md) (`sub=spiffe://sportlegion.internal/service/{name}`, scoped claims, 5-minute TTL, audience-restricted). Принимающий сервис применяет то же middleware, что и для user JWTs; авторизация по JWT scopes.
- **Service-to-service между хостами:** TLS-терминация на nginx-сайдкаре каждого хоста согласно [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md); mTLS между сайдкарами на разных хостах через Vault PKI-issued сертификаты согласно [ADR-0080](adr/0080-service-to-service-auth.md).
- **Входящие webhooks:** Telegram / WhatsApp Business / Messenger / iMessage шлют на выделенные endpoint'ы с signature headers. Платёжные провайдеры (Stripe, Razorpay, Cashfree) шлют на HMAC-подписанные endpoint'ы. Wearables (Strava, Garmin, WHOOP, Polar) шлют через OAuth 2.0 callback flows.
- **Async события:** domain-события идут через RabbitMQ-топологию выше. Celery (тоже на RabbitMQ) выполняет scheduled / retryable задачи. Airflow использует отдельный RabbitMQ vhost (`airflow`), чтобы изолировать internal-трафик от application-событий.
- **CDC:** Debezium-коннекторы стримят Postgres WAL-изменения из каждой application-БД в RabbitMQ → ClickHouse через warehouse-консьюмеров. Никакого application-level coupling между source-сервисами и warehouse.

## Observability

Каждый сервис эмитит три коррелированных сигнала, связанных общим `trace_id`, чтобы одним кликом в Grafana проваливаться от спайка метрики к соответствующим строкам логов и трассе конкретного запроса. Согласно [ADR-0018](adr/0018-opentelemetry-collector.md).

### Сигналы

- **Structured logs** через `structlog` в JSON, обогащённые `request_id`, `user_id` (или `service_caller`), `tenant_id`, `correlation_id`, `trace_id` через `structlog-contextvars`.
- **Prometheus-метрики** на `/metrics` — RED (rate / errors / duration) для HTTP-маршрутов, USE (utilisation / saturation / errors) для ресурсов, бизнес-счётчики (бронирования по статусам, RAG cache hit rate, LLM spend, notification delivery success, search query latency).
- **OpenTelemetry traces** с propagation W3C Trace-Context между всеми девятью сервисами, экспорт в Jaeger. Auto-инструментация покрывает FastAPI, SQLAlchemy, Redis, httpx, aiogram, aio-pika, websockets; manual spans для бизнес-событий.

### Стек

- **OpenTelemetry Collector** на каждом хосте как sidecar, принимает OTLP от локальных сервисов и форвардит metrics, logs, traces в их backend'ы.
- **Prometheus** скрапит `/metrics` endpoint'ы.
- **Loki** хранит structured logs.
- **Jaeger** хранит distributed traces.
- **Grafana** — единый UI для дашбордов, explore, alerting.
- **Langfuse** собирает LLM-специфичные trace'ы для `sportlegion_ai`: prompt и response каждой генерации, token counts, cost, параметры модели, user feedback. Связаны с Jaeger общим `trace_id`.

Дашборды планируются как версионируемый JSON в `ops/grafana/`, подгружаемый на старте Grafana. Пока там ничего нет — директория появляется в Phase 0 ([ROADMAP](ROADMAP.ru.md)) вместе со стеком, который будет отдавать метрики.

## Alerting

Prometheus Alertmanager роутит алерты по нескольким каналам в зависимости от severity:

- **Critical** (service down, booking 5xx rate, replication failure, payment-webhook lag, DLQ size threshold): email + Telegram + Discord, с 15-минутным repeat interval пока алерт не закроется.
- **Warning** (replication lag, cache hit rate degradation, error budget burn, глубина очередей RabbitMQ и лаг outbox-релея, dbt-test failures): Telegram + Discord.
- **Info** (деплои, daily business counters, dbt-build success): агрегируется в daily email digest.

Каждый critical-алерт несёт label `runbook_url`, указывающий в `docs/runbooks/`. Runbook существует до того, как алерт мёржится.

## Edge и доставка

Два слоя edge согласно [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md): Cloudflare на публичной границе, Nginx-сайдкары per-service на каждом хосте.

### Cloudflare (публичный edge)

- **DNS проксируется через Cloudflare** — скрывает origin IP и терминирует внешний TLS. Origin-side TLS использует Cloudflare Origin CA сертификаты.
- **WAF** отфильтровывает OWASP-атаки (SQLi, RCE-пробы, path traversal) на edge. Rate-limiting правила ограничивают booking-creation, AI-query, payment endpoint'ы per-IP и per-authenticated-user.
- **CDN** кеширует статические ассеты и избранные публичные `GET`-endpoint'ы с коротким TTL и автоматическим bypass при наличии `Authorization` header'а.
- **Load Balancer с geo-steering** распределяет трафик между origin-пулами на трёх хостах. Per-tenant custom domains (`booking.dynamoclub.ru` → tenant `dynamo`) поддержаны через DNS-записи и per-tenant origin certificates.
- **Zero-Trust Access** оборачивает внутренние поверхности (Grafana, Jaeger, Prometheus, Airflow webserver, Vault UI) email-whitelist'ом плюс multi-factor auth.

### Per-host edge stack (Nginx → HAProxy → Uvicorn)

Согласно [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md) и [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md), каждый хост несёт двухслойный edge с HAProxy HA:

- **Nginx (HTTPS edge)**: TLS-терминация от Cloudflare с Cloudflare Origin Certificates, монтируемыми Vault Agent; Cloudflare-IP allowlist блокирует bypass-попытки; real-IP forwarding через `CF-Connecting-IP`; security headers; per-host rate limiting как second layer за edge rate-limit Cloudflare.
- **HAProxy (application LB)**: принимает от Nginx, маршрутизирует по path к нужному пулу Uvicorn-воркеров сервиса; health-checks каждого upstream; slow-start и connection draining на graceful shutdown; **HA через keepalived + floating VIP** — primary HAProxy + backup HAProxy на каждом хосте с VIP failover за ~1 секунду.
- **HAProxy DB-front** (отдельный listener на `:5000` и `:5001`): polls Patroni REST API для определения текущего Postgres primary, маршрутизирует write-трафик соответственно; replica routing на `:5001`. PgBouncer согласно [ADR-0072](adr/0072-database-per-service.md) сидит на каждом Postgres-хосте.
- **Uvicorn workers**: 1-16 per service согласно worker-count budget из [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md); managed через systemd; per-route тюнинг (длинные таймауты и `proxy_buffering off` для AI streaming; WebSocket upgrade для realtime).
- **mTLS для inter-host вызовов** через Vault PKI-issued сертификаты согласно [ADR-0080](adr/0080-service-to-service-auth.md), enforced на Nginx-to-Nginx уровне для всего cross-host service-to-service трафика.

## Топология деплоя

**Три peer-class хоста** в трёх разных регионах согласно [ADR-0086](adr/0086-capacity-planning-baseline.md) (8 vCPU / 32 GB RAM / 400 GB NVMe / 32 TB bandwidth каждый) обеспечивают географическую диверсификацию, поддержку Patroni-quorum и active-active трафик согласно [ADR-0031](adr/0031-active-active-application-deployment.md). **EU-хост — primary** в Phase A согласно [ADR-0087](adr/0087-multi-region-data-residency.md). Все три хоста — **равные peers** (никаких witness-асимметрий); каждый несёт полный software-стек.

**Одна машина на континент — то ограничение, которому подчинена вся остальная топология**, и оно выбрано, а не унаследовано ([README §Ограничения выбраны, а не унаследованы](../README.ru.md#ограничения-выбраны-а-не-унаследованы)). Регион здесь содержит ровно один хост, поэтому локального пира для failover нет, и **высокая доступность может взяться только из кворума, растянутого по линкам 80–200 мс**. Именно этот единственный факт объясняет, почему пять отдельных компонентов — Postgres, etcd, Vault, ElasticSearch и RabbitMQ — представляют собой трёхчленный кворум на все три хоста, а не локально-избыточный кластер в каждом регионе; почему у них одно общее правило при разрыве (меньшинство останавливается, большинство продолжает); и почему публикация событий идёт через transactional outbox — чтобы ожидание кворумного подтверждения приходилось на фоновый релей, а не на пользовательский запрос. Любое из этих решений, прочитанное в отрыве от остальных, выглядит переусложнением; на деле это одно и то же решение, применённое пять раз.

**Inter-host transport** идёт через **WireGuard mesh** на приватной подсети `10.0.0.0/24` согласно [ADR-0089](adr/0089-wireguard-mesh-network.md). Весь cross-host трафик — Postgres replication, etcd Raft, Vault Raft, кластеризация RabbitMQ и репликация quorum-очередей, MinIO site replication, mTLS-wrapped service-вызовы — идёт через WireGuard. Public-WAN порты для этих протоколов закрыты firewall'ом.

**Disk-level reliability** согласно [ADR-0091](adr/0091-disk-reliability-raid1.md): каждый хост использует **mdadm software RAID 1** на двух NVMe-дисках. Single-drive failure не триггерит Patroni failover.

Каждый хост несёт:

- **Все девять application-сервисов**, каждый как unit (контейнер или systemd-сервис) со своим Nginx + Uvicorn-воркеры
- **Patroni-managed Postgres-нода**, участвующая в общем HA-кластере (один хост — primary в любой момент)
- **RabbitMQ-нода** — одна из трёх членов единого растянутого кластера, согласно [ADR-0079](adr/0079-rabbitmq-topology.md)
- **Vault-нода**, участвующая в трёхузловом Raft-кластере согласно [ADR-0077](adr/0077-secrets-management-vault.md)
- **ElasticSearch-нода**, участвующая в трёхузловом search-кластере согласно [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md)
- **PgBouncer-сайдкар** на каждом Postgres-хосте (согласно уточнению [ADR-0072](adr/0072-database-per-service.md))
- **HAProxy + keepalived + VIP** согласно [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md) для application LB и Postgres primary discovery
- **OpenTelemetry Collector** как sidecar
- **etcd member** для Patroni quorum (полный 3-node etcd, без witness)
- **Cloudflare Tunnel daemon** для скрытых internal-сервисов (Vault UI и т.д.)
- **Vault Agent** per service для secrets templating

Warehouse-стек (ClickHouse, Airflow webserver / scheduler / workers / triggerer) живёт на выделенном хосте (или четвёртом dedicated warehouse-хосте по мере роста) — аналитическая нагрузка отделена от транзакционного трафика.

### Postgres HA

Кластер управляется Patroni поверх 3-node etcd quorum согласно [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md). Несколько баз (по одной на сервис согласно [ADR-0072](adr/0072-database-per-service.md)) живут на одном физическом Patroni-кластере, но изолированы на уровне database, user, schema и PgBouncer-пула.

В штатном режиме primary host удерживает leader-lease; остальные хосты стримят WAL. При падении primary Patroni промоутит реплику за ~15-30 секунд; PgBouncer (читающий текущего leader через Patroni REST API) прозрачно перенаправляет все per-database connection-пулы.

Бэкапы идут на non-primary узле (WAL-G или pgBackRest), scheduled per-database для selective restore.

### Кластер RabbitMQ

Согласно [ADR-0079](adr/0079-rabbitmq-topology.md), RabbitMQ — это **один** кластер с **одной нодой на каждом из трёх хостов**, той же формы, что etcd, Vault и ElasticSearch. У quorum-очередей три члена, publish подтверждается после того, как два из них записали сообщение, поэтому потеря любого одного хоста не прерывает работу шины.

**Federation-линков нет**: единый кластер означает, что каждая нода и так видит каждый exchange и каждую очередь, а межхостовая доставка — это binding очереди, а не конфигурация. Сервисы подключаются к своей host-local ноде, две остальные — failover; `queue-leader-locator = client-local` держит лидера очереди на том хосте, который её объявил, поэтому очередь, у которой и публикующий, и потребитель в Европе, не платит round-trip до Мумбаи. Политика при разрыве — `pause_minority`: нода в меньшинстве перестаёт обслуживать клиентов, а не расходится с остальными, ровно как Postgres под `ANY 2` synchronous commit.

### Сборка и доставка

Образы собираются один раз per service и пушатся в GitHub Container Registry; каждый хост подтягивает одинаковые image-теги. Rolling deploy script согласно [ADR-0031](adr/0031-active-active-application-deployment.md) обновляет сервисы по одному хосту за раз с health-check-gating между раскатами. Cloudflare Load Balancer drain'ит обновляемый хост; после успешного деплоя и health checks трафик восстанавливается.

## Дополнительное чтение

- [Architecture Decision Records](adr/) — обоснование каждого нетривиального выбора (сто восемнадцать и растёт).
- [DESIGN](DESIGN.ru.md) — доменная модель, потоки данных, инварианты.
- [ROADMAP](ROADMAP.ru.md) — план по фазам.
- [CONTRIBUTING](../CONTRIBUTING.ru.md) — как развиваться локально и открывать pull request.
