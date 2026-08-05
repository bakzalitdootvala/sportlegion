# Технологический стек — что мы используем и зачем

> Reference по технологическим выборам SportLegion. Каждый компонент: что делает, почему выбран, какие ADR его регулируют. Читай это чтобы понять *форму* платформы без чтения 100+ ADR подряд.

**Язык:** [English](stack.md) · Русский

## Как читать этот документ

Это **таксономия**, не манифест. По каждому технологическому выбору мы рассматривали альтернативы. Каждая секция заканчивается **"выбрано потому что"** + **"альтернативы рассмотрены"** + ссылкой на ADR с полным rationale. Если несогласен — ADR это место чтобы пушить-бэкать.

Scope: production stack как спроектирован. Local development использует упрощённые варианты где отмечено.

---

## 1. Языки и runtime

### Python 3.12

Единственный backend язык по всем 9 сервисам. Production-ready, mature ecosystem, async-first idiom, strong typing через Pydantic + mypy strict mode.

**Выбрано потому что**: AI/ML экосистема overwhelmingly Python; LangChain / LangGraph / Qdrant clients Python-native; FastAPI один из лучших modern web frameworks.

**Альтернативы рассмотрены**: Go (лучше для systems-level work но weak AI/ML ecosystem), TypeScript/Node.js (хорош для некоторых сервисов но split codebase across two languages), Rust (отличен для performance-critical paths но premature для 9 cooperating services).

### uv (package manager + virtualenv)

Заменяет pip + venv + poetry combo одним fast tool. Per-service dependencies в `pyproject.toml` через `[project.optional-dependencies]` extras.

**Выбрано потому что**: 10-100× быстрее pip; strict lockfile (`uv.lock`); first-class workspace support.

---

## 2. Web framework и обработка запросов

### FastAPI ≥0.115

Async web framework для всех REST API. Pydantic-native, OpenAPI auto-generation, dependency injection.

**Выбрано потому что**: contract-first development matches наш [ADR-0070](adr/0070-inter-service-contracts-openapi.md); async aligns с high-concurrency I/O-bound workload (DB queries, HTTP calls, LLM streams); Pydantic schema validation на boundary.

**Альтернативы рассмотрены**: Litestar (newer, smaller community), Starlette (lower-level), Django REST Framework (sync-first, more batteries но heavier).

### Uvicorn (ASGI server)

Production ASGI server running FastAPI. Multiple workers per service, behind HAProxy (per [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md)).

**Выбрано потому что**: стандартный ASGI-раннер, быстрый, при необходимости позже заменяется на Granian/Hypercorn без переписывания приложения.

### Pydantic ≥2.9 + pydantic-settings ≥2.6

Data validation + typed settings. Используется везде — request bodies, response schemas, configuration, event schemas.

**Выбрано потому что**: V2 радикально быстрее V1 (ядро на Rust); строгая типизация ложится на политику mypy-strict; настройки грузятся из env и Vault-ссылок без отдельного слоя склейки.

---

## 3. Хранилища данных

### PostgreSQL (primary)

**Per-service database** в shared cluster (per [ADR-0072](adr/0072-database-per-service.md)). High-availability через Patroni (per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md)). Synchronous replication для RPO=0 (per [ADR-0088](adr/0088-synchronous-replication-postgres.md)). Row-Level Security для multi-tenancy (per [ADR-0073](adr/0073-multi-tenancy-organization.md), [ADR-0075](adr/0075-row-level-security.md)).

**Выбрано потому что**: ACID guarantees; rich type system (uuid, jsonb, citext, range types, EXCLUDE constraints); RLS для tenant isolation на DB layer; mature operational story; закрывает OLTP всех наших сервисов.

**Альтернативы рассмотрены**: MySQL (слабее семантика ограничений, нет EXCLUDE USING gist), CockroachDB (вопросы к лицензии CockroachDB Labs, избыточен на масштабе референсного развёртывания), YugabyteDB (незрелый операционный инструментарий).

### Patroni 4.1.2 + etcd

Postgres HA control plane. Leader election через etcd Raft. Auto-failover под 30 секунд (per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md)).

**Выбрано потому что**: индустриальный стандарт HA для Postgres; кворум etcd хорошо изучен; чище, чем repmgr/Stolon.

### PgBouncer

Connection pooler перед Postgres. Transaction-pooling mode. Co-located на Postgres host (не на app-хосте) per [ADR-0072](adr/0072-database-per-service.md).

**Выбрано потому что**: огромный выигрыш в производительности (Postgres — процесс на соединение; PgBouncer мультиплексирует); родной для экосистемы Postgres.

**Альтернативы рассмотрены**: PgCat (новее, меньше обкатан в бою), Odyssey (Яндекс; меньше сообщества).

### ClickHouse (warehouse)

Columnar OLAP database. Distributed cluster across 3 hosts, sharded by tenant_id (per [ADR-0103](adr/0103-symmetric-warehouse-distribution.md)). Хранит marts + long-term log archive (per [ADR-0110](adr/0110-log-storage-loki-clickhouse.md)).

**Выбрано потому что**: 10-20× compression для analytical data; sub-second queries на billions of rows; SQL-grade analytics; affordable storage для 7-year compliance retention.

**Альтернативы рассмотрены**: BigQuery (vendor lock + стоимость), Snowflake (то же самое), DuckDB (одноузловой, не кластер), TimescaleDB (расширение Postgres, медленнее на чистой аналитике), Druid (операционная сложность).

### ClickHouse Keeper

Embedded coordination service для ClickHouse cluster. Заменяет ZooKeeper dependency.

**Выбрано потому что**: родной для ClickHouse, проще в эксплуатации, чем отдельный кластер ZooKeeper.

### Redis ≥5.2

Две роли per [ADR-0031](adr/0031-active-active-application-deployment.md):

- **Host-local**: кэш (booking availability, результаты RAG-ретрива)
- **Shared cross-host**: FSM state, refresh-token blocklist, счётчики распределённого rate limit, OPA decision cache

**Выбрано потому что**: вездесущий, быстрый, простая модель данных; операции за доли миллисекунды; хорошо изученные режимы отказа.

**Альтернативы рассмотрены**: KeyDB (многопоточный форк; неясна динамика проекта), Dragonfly (новее; перспективный, но менее зрелый).

### Qdrant

Vector database для RAG corpus. Per-tenant collections (per [ADR-0051](adr/0051-qdrant-usage-patterns.md)).

**Выбрано потому что**: на Rust, быстрый, хороший гибридный поиск «фильтр + вектор», изоляция по коллекциям ложится на multi-tenancy; API по gRPC и REST.

**Альтернативы рассмотрены**: Weaviate (тяжелее, GraphQL-first), Milvus (сложнее в развёртывании), pgvector (расширение Postgres; слабее на векторных нагрузках высокой кардинальности), Pinecone (managed, vendor lock-in).

### ElasticSearch ≥8.15

Primary search engine. Per-tenant indexes, per-locale analyzers (English / French / German / Italian / Hindi + Russian для диаспоры), 3-node cluster (per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md), supersedes [ADR-0056](adr/0056-search-infrastructure-admin-catalogue.md)).

**Выбрано потому что**: индустриальный стандарт поиска; зрелые multi-tenancy паттерны; богатая экосистема анализаторов; faceted search — first-class; index aliases для zero-downtime reindex.

**Лицензия**: берём под **AGPLv3** — одну из трёх, под которыми отдаётся ElasticSearch (AGPLv3 / ELv2 / SSPL). Сток-ElasticSearch работает отдельным процессом за нашим собственным API, поэтому network-copyleft из §13 до этого репозитория не дотягивается, и ни одна ELv2-гейтед фича не используется — рассуждение и два условия, которые переворачивают выбор, в [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md).

**Альтернативы рассмотрены**: OpenSearch (Apache 2.0, governance под Linux Foundation; полноценный проект миграции, а не drop-in замена — форк разошёлся с 7.10), Typesense (легче, слабее на масштабе), Meilisearch (легче, слабее на сложных запросах), Algolia (managed; стоимость + vendor lock-in), Vespa (мощный, но операционно сложный).

### MinIO (object storage)

S3-compatible object storage. Replicated across all 3 hosts через site-replication. Хранит: documents (waivers, certificates), profile photos, AI corpus, dbt artifacts, log archives.

**Выбрано потому что**: S3-совместимый API работает с любым облачным SDK; self-hosted (нет vendor lock-in); репликация встроена; MinIO Operator для управления.

**Альтернативы рассмотрены**: Ceph (слишком тяжёл для нашего масштаба), SeaweedFS (менее зрелый), AWS S3 (vendor lock-in для этого развёртывания).

---

## 4. Messaging и event-driven

### RabbitMQ

Event bus + Celery broker. Per-domain topic exchanges с structured routing keys (per [ADR-0017](adr/0017-rabbitmq-event-bus.md), [ADR-0078](adr/0078-inter-service-event-taxonomy.md), [ADR-0079](adr/0079-rabbitmq-topology.md)). Quorum queues, DLX retry, transactional outbox для публикации. Один кластер с нодой на каждом из трёх хостов — federation нет.

**Выбрано потому что**: зрелость AMQP 0.9.1; паттерн topic exchange чисто ложится на нашу таксономию событий; quorum queues, растянутые на три хоста, переживают потерю любого из них; интеграция с Celery для фоновых задач.

**Альтернативы рассмотрены**: Kafka (избыточен для наших объёмов сообщений; выше операционная сложность), NATS JetStream (новее, менее зрелый), Redis Streams (узкоспециализированный, менее гибкий), AWS SQS+SNS (vendor lock-in).

### Celery (с librabbitmq broker)

Distributed task queue для background work. Используется в booking (очистка идемпотентности), payments (сверка), AI (офлайновая генерация эмбеддингов), warehouse (Airflow worker).

**Выбрано потому что**: ложится на нашу async-Python парадигму; обкатан в бою; интегрируется с брокером RabbitMQ.

**Альтернативы рассмотрены**: Dramatiq (проще, но менее зрелый), arq (только Redis, легче), Celery 5+ (используем его; реальной альтернативы такой же зрелости нет).

---

## 5. AI / ML stack

### LangChain ≥0.3 + LangGraph ≥0.2

LangChain handles retrievers, prompts, output parsers. LangGraph handles stateful agent orchestration (per [ADR-0016](adr/0016-rag-as-langgraph-stategraph.md), [ADR-0022](adr/0022-langchain-langgraph-role-split.md)).

**Выбрано потому что**: стандарт для продакшн-RAG-пайплайнов; паттерн state-graph совпадает с нашей декомпозицией на агентов (per [ADR-0028](adr/0028-multi-agent-role-decomposition.md)); живое сообщество.

**Альтернативы рассмотрены**: LlamaIndex (сильнее в ретриве, слабее в оркестрации), Haystack (альтернатива; меньше динамики), CrewAI / AutoGen (отклонены per [ADR-0055](adr/0055-no-crewai-no-autogen.md) — слишком высокоуровневая абстракция).

### Multi-provider LLM router (Anthropic · OpenAI · Google · DeepSeek · xAI · Sarvam)

Per [ADR-0024](adr/0024-multi-provider-chat-model-router.md) + [ADR-0101](adr/0101-multi-region-llm-routing-sarvam.md):

- **Anthropic Claude** — primary для reasoning, long-context, tool-use
- **OpenAI GPT-5.6** (Sol / Terra / Luna) — secondary, embeddings, batch API для offline workloads
- **Sarvam AI** — Indic-language router target (auto-detected через lingua-language-detector)

**Выбрано потому что**: избыточность по провайдерам (нет привязки к одному вендору); маршрутизация по возможностям, стоимости, региону и языку; Sarvam добавляет инференс, резидентный в Индии.

### Cohere Rerank + BGE-Reranker (fallback)

Cohere primary для reranking; self-hosted BGE-reranker как fallback (per [ADR-0043](adr/0043-reranker-cohere-with-bge-fallback.md)).

### Microsoft Presidio

PII redaction на LLM egress (per [ADR-0100](adr/0100-pii-redaction-presidio.md)). Встроенные country recognisers Presidio включаются под наши юрисдикции (`IN_AADHAAR`, `IN_PAN`, `IN_GSTIN`, `IN_VOTER`, `IN_PASSPORT`, `IT_FISCAL_CODE`, `IT_VAT_CODE`, `DE_TAX_ID`, `DE_ID_CARD`); индийские телефоны — это настройка региона у `PhoneRecognizer`, а не custom recogniser. Руками пишутся только `IN_IFSC`, `IN_PIN_CODE` и `FR_NIR`. Hindi NER через AI4Bharat IndicNER.

### OCR: Tesseract baseline + cloud-vision fallback

Per [ADR-0042](adr/0042-ocr-tesseract-baseline-cloud-fallback.md).

### Wearable integrations

Strava, Garmin, WHOOP, Polar через OAuth (per [ADR-0064](adr/0064-wearables-integration.md)).

---

## 6. Edge / network

### Cloudflare

L3/4/7 edge: CDN, DDoS scrubbing, WAF, bot detection, rate limiting (per [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md), [ADR-0113](adr/0113-multi-layer-ddos-protection.md)). Mumbai PoP с 2025 expansion.

**Выбрано потому что**: 500 Тбит/с ёмкости DDoS-скрабинга — ни у кого сопоставимой нет; щедрый free tier; Pro ($25/мес за зону), когда это оправдано.

### Nginx (HTTPS edge per host)

Терминирует TLS, применяет per-IP rate limits, маршрутизирует к HAProxy backend (per [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md), [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md)).

**Выбрано потому что**: лучший в классе HTTPS-edge (HTTP/2, HTTP/3, QUIC); зрелые security-заголовки; access-log структурированным JSON ложится в Loki.

### HAProxy (app + DB-front load balancer)

Two HAProxy instances per host:

- **App LB**: round-robin к Uvicorn workers; per-service backends; per-source-IP abuse stick-table
- **DB-front**: Patroni-aware routing — `:5000` writes к current primary, `:5001` reads с replicas, `:5002` sync-only replicas

**Выбрано потому что**: родные L4/L7 health-checks против Patroni REST API; stick-table экономно по памяти отслеживает злоупотребления; HTTP/2.

### keepalived

VIP failover для HAProxy HA. Floating virtual IP; ~1s failover.

### WireGuard (inter-host mesh)

Encrypted L3 overlay между 3 хостов на `10.0.0.0/24` (per [ADR-0089](adr/0089-wireguard-mesh-network.md)). Ключи и PSK на каждую пару. Весь межхостовый трафик (репликация Postgres, etcd Raft, Vault Raft, кластеризация RabbitMQ, репликация MinIO, ClickHouse Keeper) идёт через него.

**Выбрано потому что**: производительность на уровне ядра; прост в эксплуатации; шифрование обязательно, а не опционально.

**Альтернативы рассмотрены**: Tailscale / Headscale / Nebula / IPsec / OpenVPN — все отклонены для фиксированной топологии из трёх хостов, где мы хотим полный контроль над цепочкой PSK.

---

## 7. Безопасность и identity

### HashiCorp Vault

Secrets management + dynamic credentials (per [ADR-0077](adr/0077-secrets-management-vault.md)). 3-node Raft cluster.

Используемые engines:

- **KV v2** — статические секреты (ключи сторонних API, ключи подписи)
- **Database** — динамические учётки Postgres (per [ADR-0115](adr/0115-database-role-design.md))
- **PKI** — выпуск mTLS-сертификатов для service-to-service (per [ADR-0080](adr/0080-service-to-service-auth.md))
- **Transit** — encryption-as-a-service для шифрования на уровне колонок

**Выбрано потому что**: индустриальный стандарт управления секретами; динамические учётки убирают поверхность атаки на статические пароли; встроенный PKI снимает нужду в отдельном cert-manager; понятная HA-история.

### Open Policy Agent (OPA)

Standalone sidecar enforcing AuthorizationPolicy (per [ADR-0111](adr/0111-zero-trust-security-posture.md)). Policies в Rego, в `ops/security/policies/*.rego`. Default deny + fail-closed.

**Выбрано потому что**: декларативные политики аудируются как артефакты; выносит логику авторизации из кода сервисов; standalone (service mesh не требуется per [ADR-0081](adr/0081-service-mesh-not-adopted.md)).

### Microsoft Presidio (PII redaction)

См. секцию 5 (AI/ML).

### Argon2id (password hashing)

OWASP-recommended password hash через `argon2-cffi`.

### JWT (PyJWT[crypto])

Short-lived access tokens (15min) + rotating refresh tokens. Service-to-service JWTs на 5-min TTL с SPIFFE-compliant `sub`.

### nftables (host firewall)

Per-host firewall (per [ADR-0112](adr/0112-host-hardening-firewall-docker.md)).

### fail2ban

SSH brute-force defence + recidive jail.

### Tailscale (operator SSH bastion)

Zero-trust SSH access для production.

### Cloudflare Turnstile

Privacy-respecting CAPTCHA на signup, password-reset, login-after-failures, scarce-slot booking.

---

## 8. Observability

### OpenTelemetry Collector

Single telemetry backbone (per [ADR-0018](adr/0018-opentelemetry-collector.md)). Все сервисы emit traces/metrics/logs через OTel.

### Prometheus

Metrics scraping.

### Loki

Log aggregation primary (per [ADR-0110](adr/0110-log-storage-loki-clickhouse.md)). LogQL queries. Storage в MinIO. Per-tenant labels.

### Jaeger

Distributed tracing.

### Grafana

Single UI для metrics + logs + traces.

### structlog (Python)

Structured logging library. Mandatory JSON contract.

---

## 9. Data engineering platform

### Debezium (CDC)

Работает как **Debezium Server**: снимает изменения Postgres WAL через logical replication и публикует их в per-source-region routing keys на topic exchange RabbitMQ — `cdc.{region}.{schema}.{table}.{op}` (per [ADR-0035](adr/0035-analytics-boundary-cdc.md)).

### CDC transport: RabbitMQ, не Kafka

Транспорт между Debezium и ClickHouse-загрузчиками — **тот же самый RabbitMQ**, что везёт прикладные события; второго брокера нет. ClickHouse читает его через свой табличный движок с именем `Kafka`, направленный на stream-плагин RabbitMQ, чей wire-протокол он понимает достаточно близко ([ADR-0035](adr/0035-analytics-boundary-cdc.md)).

Имя движка — единственная Kafka в этой платформе. **Сама Kafka не разворачивается**: [ADR-0017](adr/0017-rabbitmq-event-bus.md) отверг её как избыточную для наших объёмов сообщений, а этот раздел до сих пор числил её «опциональным» компонентом — двумя сотнями строк ниже той фразы, которая её отвергала.

### dbt (transformations)

Warehouse transformations: staging → intermediate → marts (per [ADR-0084](adr/0084-dbt-warehouse-transformations.md)). `dbt-clickhouse` adapter.

### Apache Airflow

Orchestrator (per [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md)). CeleryExecutor с RabbitMQ broker.

### Great Expectations

Data quality framework.

---

## 10. Marketing / growth engineering

### sportlegion_marketing service

Девятый platform service (per [ADR-0107](adr/0107-marketing-service-bounded-context.md)).

### scipy.stats

Statistical significance для A/B experiments.

### lingua-language-detector

Auto-routes AI conversations между Western LLMs и Sarvam based на detected language.

---

## 11. Платежи

### Stripe (EU + US)

Payment provider для EU (Paris / Berlin / Rome) и US (LA) локаций. Cards, **SEPA Direct Debit** по трём EU-локациям (per [ADR-0068](adr/0068-subscription-billing.md)), Subscriptions API (per [ADR-0015](adr/0015-payment-provider-abstraction.md)).

### Razorpay (India primary)

India-native; UPI AutoPay first-class (per [ADR-0093](adr/0093-india-payment-providers.md)).

### Cashfree (India secondary)

India backup adapter. Failover от Razorpay.

---

## 12. Notifications

### SendGrid (transactional email)

Email delivery.

### Twilio (SMS non-IN, voice legacy)

SMS для non-Indian destinations.

### MSG91 (SMS India)

India-native SMS с TRAI DLT compliance handled (per [ADR-0095](adr/0095-trai-dlt-sms-msg91.md)).

### WhatsApp Business API через BSP (Gupshup primary)

WhatsApp messaging через Business Solution Provider (per [ADR-0094](adr/0094-whatsapp-business-api-bsp.md)).

### Telegram Bot API (aiogram ≥3.13)

Telegram messenger.

### Firebase Cloud Messaging (FCM)

Push-уведомления на Android.

### Apple Push Notification service (APNs)

Push-уведомления на iOS.

### Exotel (voice/IVR India)

OTP fallback через голосовой вызов (согласно [ADR-0105](adr/0105-voice-ivr-exotel-fallback.md)).

### Jinja2 (шаблонизация)

Кросс-канальный рендеринг шаблонов.

### phonenumbers (libphonenumber)

Нормализация в E.164, включая индийский +91.

---

## 13. Storage и packaging

### Docker

Все сервисы run в containers. Hardened daemon config (per [ADR-0112](adr/0112-host-hardening-firewall-docker.md)).

### docker-compose

Local-dev orchestration.

### RAID 1 (mdadm software)

Per-host disk reliability — 2× NVMe mirrored (per [ADR-0091](adr/0091-disk-reliability-raid1.md)).

### object-lock (B2/S3) — planned

Append-only / immutable storage для log archive (per [ADR-0110](adr/0110-log-storage-loki-clickhouse.md) amendment).

---

## 14. DevOps tooling

### Ansible

Idempotent config management для всех 3 хостов.

### Terraform (planned)

Infrastructure provisioning.

### GitHub Actions (CI/CD)

Test, lint, build, deploy pipelines.

### Renovate Bot (planned)

Auto-update dependencies через PRs.

---

## 15. Code quality

### ruff (линтер + форматер)

Строгий набор правил (согласно `pyproject.toml [tool.ruff]`).

### mypy (strict mode)

Проверка типов.

### sqlfluff

SQL-линтер для dbt-моделей и миграций (согласно [ADR-0114](adr/0114-database-schema-discipline.md)).

### bandit

Security-линтер (то подмножество, что не покрыто S-кодами ruff).

### pip-audit

Сканер уязвимостей в зависимостях (согласно [ADR-0037](adr/0037-dependency-security-and-sbom.md)).

### pytest + pytest-asyncio + pytest-cov

Раннер тестов. Маркеры: `unit`, `integration`, `e2e`, `slow`.

### testcontainers

Настоящие Postgres / Redis / RabbitMQ / ClickHouse в тестах (базы не мокаются).

### schemathesis

Contract-тестирование по OpenAPI.

### hypothesis

Property-based тестирование.

### pre-commit

Git-хуки для линта и форматирования на коммите.

### gitleaks (planned)

Сканирование секретов в коммитах.

---

## 16. Frontend (future scope)

### Web frontend — TBD

Likely Next.js / Nuxt / SvelteKit когда activated.

### Mobile — TBD

Native iOS + Android (Swift / Kotlin) или React Native / Flutter — decision deferred.

---

## 17. Стандарты и протоколы

| Стандарт | Использование |
|---|---|
| **OpenAPI 3.1** | API contracts |
| **AMQP 0.9.1** | RabbitMQ wire protocol |
| **JWT (RFC 7519)** | All token-based auth |
| **mTLS (TLS 1.3)** | Service-to-service auth |
| **SPIFFE Identifiers** | Workload identity naming |
| **ISO 8601** | Datetime serialisation (UTC always) |
| **ISO 4217** | Currency codes (USD, EUR, INR, RUB) |
| **ISO 3166-1 / 3166-2** | Country / state codes |
| **BCP 47** | Locale tags (`en-US`, `hi-IN`) |
| **E.164** | Phone number format |
| **IANA TZ database** | Timezone identifiers |
| **HSN/SAC 998314** | India GST classification для SaaS |
| **DPDP Act 2023** | India personal data law |
| **GDPR** | EU personal data law |
| **OWASP ASVS / Top 10** | Web app security baseline |

---

## 18. Что мы сознательно НЕ используем

| Anti-choice | Почему rejected |
|---|---|
| **Service mesh** (Istio/Linkerd/Cilium) | Operational complexity для нашего scale |
| **Kubernetes** | Overkill — Docker compose + Ansible достаточно |
| **CrewAI / AutoGen** | Слишком high-level abstraction; LangGraph даёт explicit control |
| **Postgres FTS** как primary search | ElasticSearch правильный tool для multi-tenant + multi-locale scale |
| **Float для money** | IEEE 754 rounding errors — bigint minor units |
| **Naive `datetime`** | Timezone-aware UTC always |
| **`varchar(N)` magic numbers** | `text` + CHECK constraint когда length matters |
| **`json` type** | `jsonb` always (binary, indexable) |
| **`BIGSERIAL` PKs** | UUID v7 (sortable, no info leak) |
| **Children's data processing** | Universal 18+ age gate eliminates surface |
| **Direct SSH на public WAN** | Bastion-only через Tailscale/Teleport |
| **Real-money wallets** | Avoids RBI Payment Aggregator licence requirement |

---

## 19. Cost summary (rough reference scale)

| Категория | Monthly cost (USD) |
|---|---|
| 3× Hostinger KVM 8 (8 vCPU/32GB/400GB NVMe/32TB) | ~$150 на длинном сроке, ~$234 помесячно — см. [cost-model.md](cost-model.md) |
| Cloudflare (Free initially; Pro когда нужно) | $0–25 per zone |
| Domain registrations | ~$1-2 (annual amortised) |
| LLM API usage (все шесть провайдеров) | $5–50 (depends на traffic) |
| MSG91 (SMS) | per-message; ~$5–20 expected |
| WhatsApp Business через BSP | per-message; ~$5–30 expected |
| MinIO storage (own VPS disks) | $0 incremental |
| Grafana Cloud Loki (free tier) | $0 (50GB/mo) |
| Backblaze B2 (object-lock log archive) | $1-5 |
| **Total baseline** | **~$170–280/мес** — строки выше в минимуме дают $167, в максимуме $282, на committed-сроке хостинга. Авторитетная разбивка — [cost-model.ru.md](cost-model.ru.md), реалистичное установившееся значение там ~$243 |

---

## См. также

- [ADR-0001 to ADR-0116](adr/) — full decision rationale для каждого выбора выше
- [ARCHITECTURE.ru.md](ARCHITECTURE.ru.md) — runtime topology
- [DESIGN.ru.md](DESIGN.ru.md) — domain model
- [ROADMAP.ru.md](ROADMAP.ru.md) — когда каждый компонент lands
- [quality-targets.ru.md](quality-targets.ru.md) — SLO / SLI / SLA per component
