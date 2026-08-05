<div align="center">

# 🏟️ SportLegion

### *Find your sport, anywhere in the world.*

**Multi-tenant SaaS-платформа для операторов сетей спортивных объектов.**
Девять кооперирующих Python-сервисов, мультиканальный customer experience, RAG-ассистент,
real-time data warehouse и выделенный growth-engineering слой.

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-≥0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Patroni_HA-336791?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![ClickHouse](https://img.shields.io/badge/ClickHouse-Distributed-FFCC01?logo=clickhouse&logoColor=black)](https://clickhouse.com/)
[![ElasticSearch](https://img.shields.io/badge/ElasticSearch-8.x-005571?logo=elasticsearch&logoColor=white)](https://www.elastic.co/)
[![Vault](https://img.shields.io/badge/HashiCorp-Vault-FFEC6E?logo=vault&logoColor=black)](https://www.vaultproject.io/)
[![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![Cloudflare](https://img.shields.io/badge/Cloudflare-Edge-F38020?logo=cloudflare&logoColor=white)](https://www.cloudflare.com/)

[![Status](https://img.shields.io/badge/status-architecture--first-blueviolet)](docs/ROADMAP.ru.md)
[![ADRs](https://img.shields.io/badge/ADRs-118-success)](docs/adr/)
[![Services](https://img.shields.io/badge/services-9-informational)](docs/per-host-inventory.ru.md)
[![Regions](https://img.shields.io/badge/active--active-EU%20·%20US%20·%20IN-orange)](docs/per-host-inventory.ru.md)
[![Compliance](https://img.shields.io/badge/compliance-GDPR%20·%20CCPA%20·%20DPDP-blue)](docs/adr/0021-compliance-posture.md)
[![Zero-trust](https://img.shields.io/badge/security-zero--trust-brightgreen)](docs/adr/0111-zero-trust-security-posture.md)
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

**Язык:** [English](README.md) · Русский

</div>

---

## Что это, за 30 секунд

SportLegion — это **эталонная архитектура (reference architecture) production-grade multi-tenant SaaS-платформы**, построенная architecture-first: **118 ADR-ов, 9 сервисов, active-active развёртывание на 3-х континентах, multi-jurisdiction compliance, полный data warehouse + growth-engineering стек** — спроектировано до того, как landит реализация, с каждым нетривиальным решением, зафиксированным в письме.

Построено вокруг одной идеи: **у спорта нет границ, платформа следует за игроком.** Индийский инженер, переехавший в Сан-Франциско, находит крикет. Американец в Бангалоре находит американский футбол. Француз в Мумбаи находит петанк. Каталог **по-настоящему глобален** — каждый вид спорта доступен везде, с per-tenant выбором facilities. Это позиционирование отличает продукт от региональных incumbent'ов (Mindbody/Glofox/Cult.fit).

Кодовая база сейчас в **architecture-first фазе** — ADR-ы, scaffold'ы, конфиги, runbook'и, design-документы. Код landит фаза за фазой по [ROADMAP](docs/ROADMAP.ru.md).

---

## Зачем это существует

Три причины, в порядке важности:

1. **Эталонная архитектура мультирегиональной multi-tenant SaaS** — одна платформа, работающая под тремя регуляторными режимами (EU / US / Индия), с полной поверхностью в scope end-to-end: domain modelling, multi-tenancy, security, compliance, observability, data engineering, marketing infrastructure, AI integration с privacy controls, cross-region deployment, disaster recovery. Построена по этому стандарту, потому что это правильный способ строить систему такой формы.
2. **Прессинг-тест дизайн-дисциплины** — построение архитектуры до кода заставляет каждое допущение быть явным. ADR-ы — антидот к "разберёмся, когда дойдём". У каждого из 118 решений есть rationale, рассмотренные альтернативы и принятые consequences.
3. **Построить реальную платформу, которая может shipнуть** — референсный тенант синтетический, продакшн-трафика по нему нет, но каждое решение — это то, которое сделало бы реальное production-развёртывание. UPI AutoPay для Индии, DPDP-aware data residency, mTLS с SPIFFE-compliant identity, Patroni HA с синхронной репликацией, off-host log archive с Object Lock — каждое из них production-развёртывание обязано сделать правильно.

---

## Ограничения выбраны, а не унаследованы

Ничто в этом репозитории не имеет свою форму из-за потолка бюджета, легаси-системы или навязанного вендора. **Каждое ограничение здесь self-imposed, и каждое выбрано потому, что убирает запасной выход.**

Managed-путь был доступен и хорошо изучен: облачный managed Postgres с кросс-региональными read-репликами, managed AMQP или Kafka-брокер, managed ElasticSearch, managed-секреты, Kubernetes под всем этим. Это работает, это ответ по умолчанию, и это более быстрый маршрут к работающей системе.

Что он ещё делает — превращает решения, ради которых этот репозиторий существует, в настройки в консоли. Режим репликации, размер кворума, что происходит со стороной в меньшинстве при разрыве, где сидит write-лидер, как сервис доказывает свою идентичность другому сервису — managed-платформа отвечает на всё это до твоего прихода, и отвечает разумно. **Эти ответы и есть архитектура.** Делегировать их — получить работающую систему и никакой проектной записи, что прямо противоположно цели.

Поэтому развёртывание намеренно берёт более трудную форму:

| Self-imposed ограничение | Что более лёгкая форма позволила бы пропустить |
|---|---|
| **Три континента, ровно по одной машине на континент** | Высокая доступность обязана браться из кворума, растянутого по линкам 80–200 мс, — локального пира для failover просто нет. Пять кворумов (Postgres, etcd, Vault, ElasticSearch, RabbitMQ) в итоге делят один домен отказа и требуют одного связного правила при разрыве вместо пяти библиотечных дефолтов ([ADR-0079](docs/adr/0079-rabbitmq-topology.md), [ADR-0088](docs/adr/0088-synchronous-replication-postgres.md)). |
| **Self-hosted stateful-слой** — никаких managed БД, брокера, поискового движка или хранилища секретов | Режим репликации, размер кворума, поведение при разрыве, размещение лидера и стратегия unseal становятся записанными решениями с альтернативами и последствиями, а не дефолтами, унаследованными от провайдера. |
| **Ни Kubernetes, ни service mesh** ([ADR-0081](docs/adr/0081-service-mesh-not-adopted.md)) | Идентичность сервиса, mTLS, политика ретраев, circuit breaking и traffic shifting приходится собирать из поимённо названных компонентов — Vault PKI, nginx-сайдкары, OPA, `tenacity`/`pybreaker`, Cloudflare LB — и обосновывать каждый отдельно. |
| **Три регуляторных режима, три часовых механизма уведомления о брише** (GDPR 72 ч, CIRCIA 72 ч, CERT-In 6 ч) | Compliance остаётся входным параметром дизайна, а не чек-листом, приделанным в конце: data residency, эндпоинты прав субъекта и инцидентные сроки формируют и схему, и рантайм ([ADR-0087](docs/adr/0087-multi-region-data-residency.md), [ADR-0099](docs/adr/0099-multi-jurisdiction-breach-response.md)). |
| **Три валюты с тремя разными правилами группировки разрядов, деванагари, получасовой офсет UTC** | Float-деньги, ручное форматирование чисел, обработка только латиницы и допущение целочасовых таймзон вскрываются в первый же день, а не в проде. `₹1,49,900.00` группируется по индийской системе лакхов, `$149,900.00` — по три, `149 900,00 €` — с другим разделителем разрядов *и* другим десятичным знаком; один `f"{amount:,.2f}"` не обслужит все три ([DESIGN §Постановка задачи](docs/DESIGN.md)). |

**У каждого из них есть условие выхода.** Ограничение, выбранное ради инженерии, которую оно заставляет делать, — это позиция, а не предпочтение, а позиция обязана быть фальсифицируемой; поэтому ADR-ы называют измеримое наблюдение, при котором предпосылка неверна и дизайн меняется. ADR-0079 — проработанный пример: если разрывы WAN станут рутиной, а не исключением, ответ не в подкручивании порогов детекции, пока алерт не замолчит, а во второй машине на регион — и с этого момента правильной становится обычная внутрирегиональная кластеризация, то есть отвергнутая в том ADR альтернатива становится решением.

---

## С высоты птичьего полёта

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│  SportLegion — multi-tenant SaaS для операторов спортивных facilities        │
│                                                                              │
│  Tagline:    "Find your sport, anywhere in the world."                       │
│  Позиционирование: Cult.fit-class member UX × Mindbody-class operator UX ×   │
│              global catalog + AI assistant + production-grade инфра          │
│                                                                              │
│  Триада:     EU + US + IN — 3 peer-class хоста, active-active                │
│  Сервисы:    9 (booking · bot · ai · payments · notifications · search ·     │
│              warehouse · realtime · marketing)                               │
│  Каналы:     Telegram · WhatsApp Business · email · push · SMS · voice IVR   │
│  Платежи:    Stripe (EU + US, с SEPA Direct Debit по всем 3 EU-локациям) · │
│              Razorpay + Cashfree (IN, UPI AutoPay first-class)              │
│  AI:         Anthropic · OpenAI · Google · DeepSeek · xAI · Sarvam           │
│  Compliance: GDPR · CCPA/CPRA · DPDP Act · DPDP SDF design с дня 1           │
│  Security:   Zero-trust (mTLS + SPIFFE + OPA + WireGuard + Vault)            │
│  Quality:    99.99% Tier-1 availability · RTO ≤30s · RPO=0                   │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## Топология развёртывания с высоты птичьего полёта

Платформа работает на **3-х peer-class хостах** на 3-х континентах — **active-active**, каждый хост гоняет **полный стек**:

```text
                          ☁️  Cloudflare Edge
                       (geo-steering · DDoS · WAF)
                                  │
         ┌────────────────────────┼────────────────────────┐
         ▼                        ▼                        ▼
   🇪🇺 Host A (EU)          🇺🇸 Host B (US)           🇮🇳 Host C (IN)
   10.0.0.1                10.0.0.2                 10.0.0.3
   8 vCPU/32GB/400GB       8 vCPU/32GB/400GB        8 vCPU/32GB/400GB
   ────────────────       ────────────────         ────────────────
   • 9× services           • 9× services            • 9× services
   • Postgres node         • Postgres node          • Postgres node
   • etcd / Vault          • etcd / Vault           • etcd / Vault
   • RabbitMQ              • RabbitMQ               • RabbitMQ
   • ClickHouse + Keeper   • ClickHouse + Keeper    • ClickHouse + Keeper
   • ElasticSearch         • ElasticSearch          • ElasticSearch
   • MinIO + Loki          • MinIO + Loki           • MinIO + Loki
   • Nginx + HAProxy       • Nginx + HAProxy        • Nginx + HAProxy
   • OPA + OTel + vector   • OPA + OTel + vector    • OPA + OTel + vector
            └─────── 🔐 WireGuard mesh — 10.0.0.0/24 ──────┘
                       (mTLS поверх WireGuard;
                       Patroni replication, etcd Raft, Vault Raft,
                       RabbitMQ federation, ClickHouse Keeper, MinIO replication)
                                  │
                                  ▼
                  🔒 Off-host архив (tamper-resistant)
                  Grafana Cloud Loki (30d) · Backblaze B2 (Object Lock 7y)
```

**Почему каждый хост гоняет всё**: cluster-style компоненты (Postgres / Vault / etcd / RabbitMQ / ClickHouse Keeper / ElasticSearch) требуют ≥3 нод для quorum-based HA. Active-active означает, что любой хост может обслуживать любого пользователя; потеря 1 хоста деградирует latency для этого региона, но не ломает сервис.

📖 **Полный per-host inventory** с capacity-цифрами, ADR-ссылками и анализом failure-режимов: [docs/per-host-inventory.ru.md](docs/per-host-inventory.ru.md)

---

## Технологический стек

<details open>
<summary><b>Click to expand</b> — полная таксономия в <a href="docs/stack.md">docs/stack.md</a></summary>

### Backend

- **Python 3.12** (`uv` для зависимостей), **FastAPI ≥0.115**, **Pydantic ≥2.9**, **Uvicorn**
- **SQLAlchemy 2.0 async**, **Alembic**-миграции
- **Celery + RabbitMQ** для фоновых задач; **aio-pika** для async AMQP

### Datastores

- **PostgreSQL** + **Patroni HA** + **PgBouncer** (per-service базы по [ADR-0072](docs/adr/0072-database-per-service.md))
- **ClickHouse** distributed cluster + **Keeper** (warehouse + log archive)
- **Redis** (cache + shared FSM state)
- **Qdrant** (RAG vector store)
- **ElasticSearch** (per-tenant search indexes, per-locale analyzers)
- **MinIO** (S3-compatible, replicated)

### AI / ML

- **LangChain + LangGraph** (RAG pipeline, three-agent decomposition)
- **Multi-LLM router**: Anthropic Claude + OpenAI GPT + Sarvam AI (Indic auto-route)
- **Cohere Rerank** + **BGE-Reranker** fallback
- **Microsoft Presidio** (PII redaction на LLM egress; включены встроенные IN/IT/DE recognisers, кастомные — `IN_IFSC` / `IN_PIN_CODE` / `FR_NIR`)
- **OCR**: Tesseract baseline + cloud-vision fallback
- **Wearables**: Strava / Garmin / WHOOP / Polar через OAuth

### Edge / Network

- **Cloudflare** (DDoS, WAF, Turnstile CAPTCHA)
- **Nginx** (HTTPS edge, rate limits)
- **HAProxy** (app load balancer + Patroni-aware DB-front)
- **keepalived** (VIP failover)
- **WireGuard** (encrypted L3 mesh между хостами)

### Security

- **HashiCorp Vault** (secrets, dynamic DB creds, PKI)
- **Open Policy Agent (OPA)** (AuthorizationPolicy enforcement, Rego)
- **Microsoft Presidio** (PII redaction)
- **Argon2id** (password hashing)
- **JWT** (short-lived, SPIFFE-compliant identity)
- **nftables** (host firewall)
- **Tailscale** (zero-trust SSH bastion)

### Observability

- **OpenTelemetry Collector** (single backbone)
- **Prometheus** (метрики)
- **Loki** + **vector.dev** (logs, с off-host Grafana Cloud + Backblaze B2 архивом)
- **Jaeger** (distributed tracing)
- **Grafana** (single UI для всего)

### Data engineering

- **Debezium** (Postgres CDC)
- **dbt** (трансформации: staging → intermediate → marts)
- **Apache Airflow** (CeleryExecutor, RabbitMQ broker)
- **Great Expectations** (data quality)

### Платежи

- **Stripe** (EU + US, с **SEPA Direct Debit** по всем трём EU-локациям — Париж / Берлин / Рим — с per-country default-payment-method отражающим локальную культуру)
- **Razorpay** (India primary, UPI AutoPay first-class)
- **Cashfree** (India secondary)

### Уведомления

- **SendGrid** (email)
- **Twilio** (SMS non-IN)
- **MSG91** (SMS IN, TRAI DLT-compliant)
- **WhatsApp Business API** через BSP (Gupshup primary)
- **Telegram Bot API** (`aiogram`)
- **FCM + APNs** (mobile push)
- **Exotel** (voice IVR для OTP fallback в IN)

### DevOps

- **Ansible** (host-конфигурация, идемпотентная)
- **Terraform** (third-party config: Cloudflare/B2/Grafana Cloud/Tailscale/GitHub)
- **Cockpit** (system management UI)
- **Portainer Business Edition** (Docker management UI; бесплатная 3-нодовая лицензия)
- **GitHub Actions** (CI/CD)
- **Renovate Bot** (dependency updates)

### Качество кода

- **ruff** (lint + format), **mypy strict**, **sqlfluff** (SQL lint)
- **pytest** + **testcontainers** + **schemathesis** + **hypothesis**
- **bandit** + **pip-audit** + **gitleaks** (security scanning)
- **pre-commit** hooks

### Что мы намеренно **НЕ** используем

- **Service mesh** (Istio/Linkerd/Cilium) — замещающие механизмы названы поимённо и на этом размере дешевле: Vault PKI + nginx-сайдкары для mTLS, JWT service identity, OPA для авторизации, `tenacity`/`pybreaker` для устойчивости ([ADR-0081](docs/adr/0081-service-mesh-not-adopted.md))
- **Kubernetes** — на трёх хостах задач планирования, которые он решает, не существует, а операционная поверхность, которую он добавляет, существует. Триггеры пересмотра записаны, а не оставлены на вкус
- **Managed-сервисы облака** для stateful-слоя — см. [Ограничения выбраны, а не унаследованы](#ограничения-выбраны-а-не-унаследованы). Managed-брокер или БД отвечают на вопросы кворума, разрыва и размещения лидера до того, как мы до них дойдём, а эти ответы и есть дизайн
- **CrewAI / AutoGen** — абстракция выше того уровня, где живут интересные агентные решения; LangGraph держит состояние и поток управления явными
- **Postgres FTS как primary search** — primary у нас ElasticSearch; FTS остаётся только аварийным фолбэком
- **Float для денег** — bigint minor units везде; и никакого ручного форматирования сумм, потому что три валюты референсного тенанта группируют разряды тремя разными способами
- **Naive datetime** — UTC всегда по [ADR-0104](docs/adr/0104-timezone-handling-invariant.md), вынуждено таймзоной с получасовым офсетом в референсном тенанте

</details>

---

## Раскладка репозитория

```text
sportlegion/
├── sportlegion_booking/       # Транзакционное ядро: бронирования, каталог, юзеры, tenant'ы, auth
├── sportlegion_bot/           # Multi-messenger: Telegram + WhatsApp Business через BSP
├── sportlegion_ai/            # RAG-ассистент: LangGraph + multi-LLM router (Sarvam для Indic)
├── sportlegion_payments/      # Stripe (EU+US, SEPA по всему EU) / Razorpay / Cashfree, subscription lifecycle
├── sportlegion_notifications/ # Push (FCM/APNs) + email + SMS + WhatsApp + voice IVR fan-out
├── sportlegion_search/        # ElasticSearch primary; per-tenant indexes; Hindi analyzer
├── sportlegion_warehouse/     # Debezium CDC + ClickHouse star schema + dbt + Airflow
├── sportlegion_realtime/      # WebSocket / SSE для live availability + admin dashboards
├── sportlegion_marketing/     # Campaign orchestration, A/B-тесты, lifecycle automation
│
├── docs/
│   ├── ARCHITECTURE.ru.md     # Runtime-топология и компонентная карта
│   ├── DESIGN.ru.md           # Доменная модель, инварианты, потоки данных
│   ├── ROADMAP.ru.md          # Phased delivery plan
│   ├── stack.md               # Таксономия технологий с rationale на каждый выбор
│   ├── per-host-inventory.ru.md # Канонический per-host inventory + диаграмма
│   ├── i18n.md                # i18n engineering reference
│   ├── quality-targets.ru.md  # SLO / SLI / SLA каталог
│   ├── marketing/             # GTM playbook'и, channel matrix, brand guidelines, pricing
│   └── adr/                   # 118 Architecture Decision Records
│
├── ops/
│   ├── edge/                  # Nginx + HAProxy + keepalived конфиги (Jinja-templated)
│   ├── firewall/              # nftables ruleset + Cloudflare-IP refresh скрипт
│   ├── host/                  # SSH + Docker + sysctl hardening, Ansible playbook
│   ├── security/policies/     # OPA Rego policies (service-to-service, tenant isolation)
│   └── terraform/             # Third-party config-as-code (Cloudflare/B2/Grafana/Tailscale)
│
├── pyproject.toml             # Per-service dependency extras
├── Makefile                   # Стандартные команды разработчика/оператора
└── tests/                     # Shared test utilities и fixtures
```

У каждого сервиса своя dependency group в `pyproject.toml`, свой Docker-образ, своя БД в shared Postgres-кластере (по [ADR-0072](docs/adr/0072-database-per-service.md)), свой deploy lifecycle и своя билингвальная (EN+RU) README.

---

## Ключевые design-принципы

### 1. Architecture-first методология

Полная архитектура до кода. **118 ADR-ов** фиксируют каждое нетривиальное решение с контекстом, rationale, рассмотренными альтернативами и принятыми consequences. Реализация landит по фазам [ROADMAP](docs/ROADMAP.ru.md) — но дизайн-дисциплина шипится первой.

### 2. Девять сервисов, чёткие границы

Каждый сервис владеет одним bounded context со своей БД (по [ADR-0072](docs/adr/0072-database-per-service.md)), своей deploy cadence и своим failure domain (по [ADR-0071](docs/adr/0071-service-decomposition-nine-services.md), amended для marketing как 9-й сервис по [ADR-0107](docs/adr/0107-marketing-service-bounded-context.md)).

### 3. Contract-first inter-service communication

Сервисы общаются через **HTTP с JWT** (user identity или SPIFFE-compliant service identity по [ADR-0080](docs/adr/0080-service-to-service-auth.md)) и **RabbitMQ events** с версионированными схемами (по [ADR-0078](docs/adr/0078-inter-service-event-taxonomy.md)). Прямой database access через границы сервисов запрещён.

### 4. Multi-tenant с дня один

`tenant_id` на каждой бизнес-таблице. **Postgres Row-Level Security** энфорсит изоляцию на уровне БД (по [ADR-0073](docs/adr/0073-multi-tenancy-organization.md), [ADR-0075](docs/adr/0075-row-level-security.md)) — defence in depth даже если application code скомпрометирован.

### 5. Conflict-free, idempotent бронирования

PostgreSQL `EXCLUDE USING gist` constraints предотвращают перекрывающиеся confirmed appointments на уровне БД (по [ADR-0004](docs/adr/0004-booking-conflict-detection.md)) — не в application code, где могут проскочить баги. SHA-256 idempotency keys по [ADR-0005](docs/adr/0005-idempotency-via-sha256-keys.md).

### 6. Active-active через три континента

3 peer-class хоста (EU + US + IN). Симметричная топология с WireGuard mesh по [ADR-0089](docs/adr/0089-wireguard-mesh-network.md), Patroni-managed Postgres HA по [ADR-0019](docs/adr/0019-postgres-ha-patroni-etcd.md), federation-replicated RabbitMQ, distributed ClickHouse warehouse по [ADR-0103](docs/adr/0103-symmetric-warehouse-distribution.md).

### 7. Defence in depth

**Cloudflare → Nginx sidecar → HAProxy → Uvicorn** на edge (по [ADR-0076](docs/adr/0076-edge-architecture-nginx-sidecar.md), [ADR-0090](docs/adr/0090-edge-load-balancing-nginx-haproxy.md)). **WireGuard mesh** между хостами. **mTLS + JWT** на app-уровне. **Секреты в Vault** (по [ADR-0077](docs/adr/0077-secrets-management-vault.md)). **5-layer DDoS protection** (по [ADR-0113](docs/adr/0113-multi-layer-ddos-protection.md)).

### 8. Zero-trust security posture

Network location ≠ trust. Каждый запрос аутентифицирован и авторизован явно. **OPA-evaluated AuthorizationPolicy** в Rego (по [ADR-0111](docs/adr/0111-zero-trust-security-posture.md)). **5-минутный service-to-service JWT TTL**. **SPIFFE-compliant workload identity**. **Bastion-only production SSH** через Tailscale. **Микросегментация** на уровне host firewall.

### 9. Реальная data-платформа

**Debezium CDC → ClickHouse warehouse → dbt-трансформации → star-schema marts с SCD Type 2 → Airflow orchestration → reverse-ETL** обратно в operational сервисы (по ADR-ам [0082](docs/adr/0082-warehouse-data-layers.md), [0083](docs/adr/0083-warehouse-star-schema-scd2.md), [0084](docs/adr/0084-dbt-warehouse-transformations.md), [0085](docs/adr/0085-airflow-data-pipeline-orchestration.md), [0103](docs/adr/0103-symmetric-warehouse-distribution.md)).

### 10. Triada-aware compliance

**GDPR** (EU), **CCPA/CPRA** (US), **DPDP Act 2023** (Индия). Спроектировано как **Significant Data Fiduciary** с дня 1 (по [ADR-0098](docs/adr/0098-dpdp-act-compliance-posture.md)). **Универсальный 18+ age gate** устраняет children's-data сложность (по [ADR-0097](docs/adr/0097-universal-18-plus-age-gate.md)). **Multi-jurisdiction breach response** (CERT-In + DPDP + national CSIRT + CISA + FTC HBNR по [ADR-0099](docs/adr/0099-multi-jurisdiction-breach-response.md)). **PII redaction через Microsoft Presidio** на каждом LLM egress (по [ADR-0100](docs/adr/0100-pii-redaction-presidio.md)).

### 11. Tamper-resistant observability

**Loki** для hot-path логов (30d retention) + **ClickHouse** для cold-path log analytics (7y retention) + **off-host archival** в Grafana Cloud Loki + Backblaze B2 с Object Lock — даже при полном compromise кластера evidence trail выживает (по [ADR-0110](docs/adr/0110-log-storage-loki-clickhouse.md)).

### 12. Growth engineering как first-class

`sportlegion_marketing` — **9-й сервис** — campaign orchestration, аудиторная сегментация против warehouse marts, A/B-эксперименты (с дисциплиной statistical-significance), lifecycle automation, attribution. Стратегический комплемент в `docs/marketing/` (channel matrix, GTM playbook'и per-region, brand guidelines).

---

## Quality posture

| Tier | Availability | RTO | RPO | Latency p95 | Сервисы |
|---|---|---|---|---|---|
| **Tier 1** | 99.99% | ≤30s | **0** | ≤80ms (read) / ≤200ms (write) | booking, payments |
| **Tier 2** | 99.9% | ≤2min | ≤5min | ≤500ms | bot, ai, notifications, search, realtime, marketing |
| **Tier 3** | 99.5% | ≤24h | varies | analytical | warehouse |

Полный SLO / SLI / SLA каталог: [docs/quality-targets.ru.md](docs/quality-targets.ru.md).

**DORA metrics target**: Elite tier (deploy frequency on-demand, lead time <1ч, change failure rate <5%, MTTR <1ч).

---

## Security posture

- ✅ **Zero-trust** ([ADR-0111](docs/adr/0111-zero-trust-security-posture.md)) — текущее состояние, не aspirational
- ✅ **mTLS** между сервисами через Vault PKI (5-min cert TTL)
- ✅ **SPIFFE-compliant** workload identity (`spiffe://sportlegion.internal/service/{name}`)
- ✅ **OPA** AuthorizationPolicy enforcement (Rego, default-deny, fail-closed)
- ✅ **WireGuard mesh** — encrypted L3 между всеми хостами
- ✅ **Vault** для секретов — dynamic DB credentials, PKI, transit encryption
- ✅ **RLS** на Postgres — defence-in-depth tenant isolation
- ✅ **PII redaction** на LLM egress (Microsoft Presidio, встроенные country recognisers + 3 кастомных)
- ✅ **5-layer DDoS protection** (Cloudflare + Nginx + HAProxy + slowapi + DB timeouts)
- ✅ **CAPTCHA** (Cloudflare Turnstile, action-pinned, anti-scalper)
- ✅ **Универсальный 18+ age gate** — устраняет DPDP/COPPA/GDPR child-data сложность
- ✅ **Multi-jurisdiction breach response** (CERT-In 6h + DPDP + GDPR DPA 72h + CISA + state AGs)
- ✅ **Off-host log archive** с Object Lock (compliance mode) — tamper-resistant
- ✅ **Host hardening** — nftables deny-by-default, hardened SSH (WireGuard-only), Docker user-ns remap
- ✅ **Bastion-only production access** через Tailscale (MFA + session recording)
- ✅ **Quarterly tabletop exercises** (DDoS / breach / ransomware / health-data сценарии)

---

## Документация

- 📐 **[Архитектура](docs/ARCHITECTURE.ru.md)** — runtime-топология и компонентная карта
- 🧱 **[Дизайн](docs/DESIGN.ru.md)** — доменная модель, инварианты, потоки данных
- 🛣️ **[Roadmap](docs/ROADMAP.ru.md)** — 25-фазовый delivery plan
- 📊 **[Quality targets](docs/quality-targets.ru.md)** — SLO / SLI / SLA каталог
- 🧰 **[Tech stack](docs/stack.md)** — каждый компонент, зачем, отвергнутые альтернативы
- 🖥️ **[Per-host inventory](docs/per-host-inventory.ru.md)** — что гоняется на каждом из 3-х хостов
- 🌐 **[i18n](docs/i18n.md)** — internationalisation engineering reference
- 📣 **[Marketing strategy](docs/marketing/)** — channel matrix, GTM, brand, pricing
- 📋 **[Architecture Decision Records](docs/adr/)** — 118 ADR-ов (Nygard format)
- 🤝 **[Contributing](CONTRIBUTING.md)** — dev environment, conventions, PR workflow
- 🔐 **[Security policy](SECURITY.md)** — vulnerability disclosure
- 📜 **[Changelog](CHANGELOG.md)** — release history

---

## Статус

**Architecture-first фаза.** 118 ADR-ов land'нуты; runtime-код landит по фазам в [ROADMAP](docs/ROADMAP.ru.md). Сервисы scaffold'нуты с `__init__.py` + `config.py`; полная реализация начинается на Фазе 0 (платформенный субстрат).

Для текущей картины начни с [ADR index](docs/adr/) и [Roadmap](docs/ROADMAP.ru.md). [`docs/per-host-inventory.ru.md`](docs/per-host-inventory.ru.md) — самый быстрый способ ухватить shape развёртывания.

---

## Reference UX-паттерны per-region

Operator UX платформы информирован best-in-class региональными incumbent'ами:

- 🇺🇸 **US** — **Mindbody**-class (slot booking, class management, freeze/pause memberships, referrals)
- 🇪🇺 **EU** — **Glofox**-class с GDPR-by-design дисциплиной
- 🇮🇳 **IN** — **Cult.fit**-class с India-native примитивами (UPI AutoPay, WhatsApp-first comms, Hindi locale, GST-compliant invoicing)

Core booking-примитивы — 1-часовая session unit, per-tenant catalog selection из глобального registry — единообразны по всем регионам по [ADR-0109](docs/adr/0109-global-sport-catalog.md).

---

## Лицензия

[MIT](LICENSE).

<div align="center">

---

**SportLegion** — *Find your sport, anywhere in the world.* 🏟️

Спроектировано с дисциплиной. Построено с заботой. Документировано потому что это важно.

</div>
