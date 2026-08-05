# sportlegion_search

> Поиск и агрегация — ElasticSearch primary, per-tenant indexes, per-locale analyzers, faceted catalog и admin global search.

**Язык:** [English](README.md) · Русский

## 1. Назначение и bounded context

`sportlegion_search` — **search и aggregation surface** платформы. Обслуживает catalog discovery для конечных пользователей (сессии, классы, ресурсы, программы, инструкторы), admin global search для персонала ("type to find anything") и faceted aggregations, питающие filter UIs. Это **read-only projection** state'а, которым владеют другие сервисы — он не пишет в source-of-truth таблицы.

Bounded context покрывает:

- **ElasticSearch как поисковый движок.** Per-tenant indexes с per-locale analyzers (Standard для английского / fallback, French Snowball, German Snowball с `german_normalization`, Italian Snowball, Hindi analyzer с Devanagari-нормализацией через `indic-icu` / custom `icu_tokenizer` + `hindi_normalization` + `hindi_stemmer`, Russian Snowball для диаспоры), index templates per entity, alias-based zero-downtime reindex (по [ADR-0092](../docs/adr/0092-search-engine-elasticsearch-primary.md), который supersedes ранний [ADR-0056](../docs/adr/0056-search-infrastructure-admin-catalogue.md) на Postgres FTS).
- **Catalog search.** Сессии, классы, ресурсы, программы, инструкторы с faceted-фильтрами (вид спорта, локация, временное окно, ценовой диапазон, skill level, инструктор).
- **Admin global search.** Cross-entity поиск для персонала — найти бронь по частичному имени клиента, найти класс по инструктору, найти tenant по домену.
- **Indexer pipeline.** Потребляет CDC-события и domain-события, проецирует в документы ElasticSearch, управляет reindexing под alias swap.
- **Reconciliation.** Периодическая reconciliation против source-of-truth сервисов для отлова drift; эмитит события на обнаруженной divergence.

Out of scope: write paths (каждой сущностью владеет другой сервис), full-text по private user data вне каталога (если вообще нужно — обрабатывается owning-сервисом), исторические аналитические агрегаты (`sportlegion_warehouse`).

## 2. Public surface

### REST API

Версионирован под `/api/v1/...`, контракт в `docs/openapi/search.yaml`:

- `/api/v1/catalog/search` — публичный faceted catalog search (сессии, классы, ресурсы, программы).
- `/api/v1/catalog/suggest` — autocomplete / type-ahead.
- `/api/v1/catalog/aggregations` — counts и facet buckets для filter UIs.
- `/api/v1/admin/search` — staff cross-entity search (требует staff JWT).
- `/api/v1/admin/reindex/{entity}` — operator-triggered reindex (требует platform-admin JWT).

End-user endpoints принимают либо user JWT (для personalised ranking и tenant scoping), либо public anonymous request (для public catalog browsing внутри tenant).

### Публикуемые события

Публикуются в topic exchange `sportlegion.search.events`:

- `search.index_lag_detected.v1` — indexer lag пробил threshold.
- `search.reconciliation_drift_detected.v1` — periodic reconciliation нашла divergence между source и index.
- `search.reindex_completed.v1` — alias swap завершён после reindex job.

### Потребляемые события

Подписан на CDC-топики (по [ADR-0035](../docs/adr/0035-analytics-boundary-cdc.md)) и domain-события:

- Из `sportlegion.booking.events`: `session.scheduled.v1`, `session.cancelled.v1`, `session.rescheduled.v1`, `class.scheduled.v1`, `class.cancelled.v1`, `class.capacity_changed.v1`, `tenant.provisioned.v1`, `tenant.suspended.v1`, `user.profile_updated.v1` (для профилей инструкторов).
- Из CDC-топиков entity-таблиц: row-level changes на projection-relevant таблицы.

Indexer pipeline применяет идемпотентные upserts с ключом `(tenant_id, entity_type, entity_id)`.

### Real-time каналы

Нет. Поиск — pull API; live availability принадлежит `sportlegion_realtime`.

## 3. Зависимости

### Внутренние зависимости

- **ElasticSearch cluster** — primary store; per-tenant indexes с rollover и ILM (по [ADR-0092](../docs/adr/0092-search-engine-elasticsearch-primary.md)).
- **Redis (host-local)** — query result cache, suggester payload cache.
- **RabbitMQ** — публикует search-события, потребляет CDC и domain-события.
- **HashiCorp Vault** — ElasticSearch credentials и TLS material (по [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — синхронный HTTP для fact validation во время reconciliation; не на hot search path.

### Внешние зависимости

Прямых нет. ElasticSearch self-hosted на тех же трёх peer-class хостах.

## 4. Конфигурация

### Переменные окружения

Префикс `SPORTLEGION_SEARCH_`, см. [sportlegion_search/config.py](config.py) для типизированной схемы. Обязательные:

- `ELASTICSEARCH_URLS` — comma-separated cluster node URLs.
- `ELASTICSEARCH_USERNAME_REF`, `ELASTICSEARCH_PASSWORD_REF` — Vault references.
- `ELASTICSEARCH_CA_CERT_PATH` — CA cert для TLS к кластеру.
- `REDIS_LOCAL_URL` — query cache.
- `RABBITMQ_URL` — AMQP DSN.
- `BOOKING_SERVICE_URL` — internal HTTP target для reconciliation.

### Vault paths

- `secret/sportlegion/search/elasticsearch/credentials` — service account для ES-кластера.
- `secret/sportlegion/search/elasticsearch/tls` — CA / client certs.
- Dynamic Postgres credentials нет — search-сервис не владеет Postgres БД.

### Feature flags

Читаются из центрального feature-flag store (по [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Релевантные search-флаги: `personalised_ranking_enabled`, `indic_analyzer_enabled` (pipeline Hindi-нормализации для IN-tenant'ов), `cross_cluster_search_enabled` (отложен по ROADMAP Phase 17.5), `query_cache_enabled`.

## 5. Локальная разработка

### Prerequisites

- Python 3.12 с проектным `uv` virtualenv.
- Docker Compose stack: `elasticsearch` (single-node mode для dev), `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- Достаточно host RAM для ES single-node (≥4 GB allocated).

### Запуск сервиса

```bash
docker compose up -d elasticsearch redis rabbitmq vault-dev otel-collector
make search-bootstrap-templates
make search-reindex
make run svc=search
```

Сервис биндится на `127.0.0.1:8006`. `make search-bootstrap-templates` устанавливает index templates и component templates; `make search-reindex` заполняет indexes из fresh fetch против source-of-truth сервисов.

### Запуск тестов

```bash
make test svc=search
make test svc=search type=e2e
```

End-to-end тесты гоняются против реального (single-node) ElasticSearch контейнера — без mock'ов поискового движка.

### Миграции

SQL-миграций для этого сервиса **нет**. Schema живёт в ElasticSearch index templates, управляется кодом под `sportlegion_search/index_templates/`. Template upgrades следуют alias-swap reindex через `make search-reindex` и `make search-reconcile`.

## 6. SLO и SLA

`sportlegion_search` — **Tier 2** сервис (degraded search падает на меньший candidate set из cache; degraded admin global search влияет на staff, но не на клиентов). Targets по [docs/quality-targets.ru.md](../docs/quality-targets.ru.md):

- Availability: **99.9%**.
- Catalog search latency p95: **≤120 ms**.
- Suggest / autocomplete latency p95: **≤80 ms**.
- Indexer lag p95 (событие → index visible): **≤2 с**.
- Reconciliation drift: **≤0.05%** rolling 24-hour window; `search.reconciliation_drift_detected.v1` пейджит при пробое.
- RTO: **≤2 минуты**.
- RPO: не применимо как primary store; восстанавливается из source за bounded recovery window.

## 7. Cross-references

### Связанные ADR

Search и indexing: [0035](../docs/adr/0035-analytics-boundary-cdc.md), [0044](../docs/adr/0044-admin-panel-sqladmin-mvp.md), [0056](../docs/adr/0056-search-infrastructure-admin-catalogue.md) (superseded by [0092](../docs/adr/0092-search-engine-elasticsearch-primary.md)), [0092](../docs/adr/0092-search-engine-elasticsearch-primary.md).

I18n и локаль: [0013](../docs/adr/0013-i18n-via-jsonb.md).

Платформа и инфраструктура: [0031](../docs/adr/0031-active-active-application-deployment.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0086](../docs/adr/0086-capacity-planning-baseline.md), [0089](../docs/adr/0089-wireguard-mesh-network.md).

Межсервисные контракты: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### Системная документация

- [docs/ARCHITECTURE.ru.md](../docs/ARCHITECTURE.ru.md) — runtime-топология и карта сервисов.
- [docs/DESIGN.ru.md](../docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [docs/ROADMAP.ru.md](../docs/ROADMAP.ru.md) — фазированный план поставки (Phase 17 = ES primary, Phase 17.5 = отложенный CCR/CCS).
- [docs/quality-targets.ru.md](../docs/quality-targets.ru.md) — каталог SLO / SLI / SLA.
- [docs/adr/](../docs/adr/) — полный индекс ADR.
