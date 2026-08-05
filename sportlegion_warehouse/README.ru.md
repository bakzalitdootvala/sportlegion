# sportlegion_warehouse

> Аналитическая платформа — Debezium CDC в ClickHouse, dbt staging/intermediate/marts, Airflow-оркестрация, reverse-ETL, ML retraining.

**Язык:** [English](README.md) · Русский

## 1. Назначение и bounded context

`sportlegion_warehouse` — **аналитическая data-платформа** компании. Принимает row-level changes из каждого operational сервиса через Debezium CDC, лэндит их в ClickHouse, трансформирует через многослойный dbt-проект в star-schema marts с SCD Type 2 dimensions, экспонирует marts для BI / dashboards / reverse-ETL и оркестрирует всё через Airflow.

Bounded context покрывает:

- **CDC ingestion.** Debezium-коннекторы per source Postgres database стримят changes в raw layer (по [ADR-0035](../docs/adr/0035-analytics-boundary-cdc.md)).
- **Многослойный dbt-проект.** `staging → intermediate → marts` по [ADR-0082](../docs/adr/0082-warehouse-data-layers.md) и [ADR-0084](../docs/adr/0084-dbt-warehouse-transformations.md), с ClickHouse adapter.
- **Star schema с SCD Type 2.** Fact-таблицы (`fct_bookings`, `fct_payments`, `fct_class_attendance`, `fct_ai_interactions`, `fct_notification_deliveries`) и dimensions (`dim_users`, `dim_tenants`, `dim_resources`, `dim_classes`, `dim_locations`) с SCD Type 2 history через dbt snapshots (по [ADR-0083](../docs/adr/0083-warehouse-star-schema-scd2.md)).
- **Airflow-оркестрация.** CeleryExecutor с RabbitMQ broker (отдельный vhost от operational events), DAG library для ingestion, transformation, reverse-ETL, ML retraining (по [ADR-0085](../docs/adr/0085-airflow-data-pipeline-orchestration.md)).
- **Reverse-ETL.** Выбранные mart aggregates пушатся обратно в operational сервисы для derived metrics (e.g. user lifetime value, churn risk score, recommendation cache invalidation).
- **ML retraining pipelines.** Периодические feature-view rebuilds и embedding refreshes для `sportlegion_ai`.
- **BI surface.** Read-only ClickHouse access для дашбордов (Metabase / Superset поздняя фаза).

У этого сервиса **нет синхронного user-facing API**. Это batch / streaming платформа с внутренним Airflow UI для операторов.

Out of scope: транзакционные writes (каждый факт приходит из source-сервиса), real-time UI updates (`sportlegion_realtime`), conversational AI (`sportlegion_ai` потребляет warehouse outputs только для offline training).

## 2. Public surface

### REST API

Для конечных пользователей нет. Internal интерфейсы:

- **Airflow web UI** на `https://airflow.<region>.sportlegion.internal` (staff JWT через SSO) для DAG monitoring и operator triggers.
- **dbt artifacts**: `manifest.json`, `catalog.json`, `run_results.json` публикуются в object storage после каждого run; потребляются `dbt-docs` static site.
- **ClickHouse HTTP / native protocol** для BI tools и operator queries (read-only роли per role).

### Публикуемые события

Публикуются в topic exchange `sportlegion.warehouse.events`:

- `warehouse.daily_load_completed.v1` — full daily transformation chain завершён.
- `warehouse.feature_view_updated.v1` — ML feature view rebuilt; потребляется `sportlegion_ai` для refresh recommendation cache.
- `warehouse.dq_check_failed.v1` — dbt test упал; пейджит on-call data engineer.
- `warehouse.reverse_etl_pushed.v1` — reverse-ETL batch доставлен в operational сервис.

### Потребляемые события

Потребляются через Debezium CDC (не прямая подписка на domain-события — CDC это boundary):

- CDC streams из каждой source Postgres БД (`sportlegion_booking_db`, `sportlegion_payments_db`, `sportlegion_notifications_db`, `sportlegion_search_db`). У AI и бота базы нет ([ADR-0072](../docs/adr/0072-database-per-service.md)); нужное от них приходит событиями на шину.
- Domain event topics, потребляемые ingestion DAGs, которым нужна event semantics, а не row state (e.g. `ai.skill_invoked.v1` для AI usage analytics).

### Real-time каналы

Нет. Warehouse — batch + micro-batch; live signals принадлежат `sportlegion_realtime`.

## 3. Зависимости

### Внутренние зависимости

- **Debezium** — CDC-коннекторы per source Postgres (по [ADR-0035](../docs/adr/0035-analytics-boundary-cdc.md)).
- **ClickHouse cluster** — analytical store; star-schema marts, SCD Type 2 history (по [ADR-0083](../docs/adr/0083-warehouse-star-schema-scd2.md)).
- **dbt** — transformation framework (по [ADR-0084](../docs/adr/0084-dbt-warehouse-transformations.md)); проект под [sportlegion_warehouse/dbt/](dbt/).
- **Airflow** — оркестрация (по [ADR-0085](../docs/adr/0085-airflow-data-pipeline-orchestration.md)); DAGs под [sportlegion_warehouse/airflow/](airflow/).
- **RabbitMQ (отдельный vhost)** — Celery broker для Airflow CeleryExecutor; изолирован от operational events vhost.
- **Object storage (MinIO/S3)** — dbt artifacts, Airflow logs, training-set snapshots, model checkpoints.
- **HashiCorp Vault** — credentials для source Postgres dynamic users, ClickHouse, MinIO, reverse-ETL targets (по [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).

### Внешние зависимости

Прямых нет. Все sources, sinks и orchestrators — внутренние.

## 4. Конфигурация

### Переменные окружения

Префикс `SPORTLEGION_WAREHOUSE_`, см. [sportlegion_warehouse/config.py](config.py) для типизированной схемы. Обязательные:

- `CLICKHOUSE_URL`, `CLICKHOUSE_USERNAME_REF`, `CLICKHOUSE_PASSWORD_REF` — доступ к analytical store.
- `RABBITMQ_AIRFLOW_URL` — Celery broker (отдельный vhost).
- `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_ACCESS_KEY_REF`, `OBJECT_STORAGE_SECRET_KEY_REF` — artifact storage.
- `DEBEZIUM_KAFKA_CONNECT_URL` — Debezium / Kafka Connect REST endpoint для управления коннекторами.
- Per-source Postgres DSNs как `WAREHOUSE_SOURCE_<SERVICE>_DSN` для reconciliation jobs (read-only).

### Vault paths

- `secret/sportlegion/warehouse/clickhouse/credentials` — ClickHouse service accounts (writer, reader).
- `secret/sportlegion/warehouse/object-storage` — MinIO / S3 keys.
- `database/creds/warehouse-source-{service}-ro` — dynamic read-only credentials для каждой source Postgres БД.
- `secret/sportlegion/warehouse/reverse-etl/{target_service}` — credentials для reverse-ETL push targets.

### Feature flags

Читаются из центрального feature-flag store (по [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Релевантные warehouse-флаги: `reverse_etl_enabled`, `feature_view_rebuild_enabled`, `dbt_freshness_alerts_enabled`.

## 5. Локальная разработка

### Prerequisites

- Python 3.12 с проектным `uv` virtualenv (для orchestration кода).
- Docker Compose stack: `clickhouse`, `kafka`, `kafka-connect` (с Debezium плагинами), `airflow-webserver`, `airflow-scheduler`, `airflow-worker`, `rabbitmq`, `vault-dev`, `minio`, `otel-collector`.
- Source-service Postgres БД доступны (типично — поднимаются compose-стеки всех source-сервисов вместе).

### Запуск сервиса

```bash
docker compose up -d clickhouse kafka kafka-connect airflow-webserver airflow-scheduler airflow-worker rabbitmq vault-dev minio otel-collector
make warehouse-debezium-register
make warehouse-clickhouse-bootstrap
make dbt-deps
make dbt-seed
make dbt-run
```

Long-running Python-сервиса для запуска нет — warehouse работает как Debezium-коннекторы + ClickHouse + Airflow DAGs + dbt. Airflow web UI на `http://localhost:8080`.

### Запуск тестов

```bash
make test svc=warehouse
make dbt-test
make warehouse-airflow-dag-test
```

dbt-тесты ассертят mart-level инварианты; Airflow DAG-тесты валидируют task graph integrity и operator wiring.

### Миграции

Alembic-style миграций для этого сервиса **нет**. Schema-изменения происходят как:

- ClickHouse DDL через dbt model definitions (`{{ config(materialized='table') }}` для новых marts).
- Конфигурация Debezium-коннекторов через `make warehouse-debezium-register`.
- Airflow DAG-код под [sportlegion_warehouse/airflow/dags/](airflow/).

## 6. SLO и SLA

`sportlegion_warehouse` — **Tier 3** сервис (analytical / batch — operational системы не страдают от warehouse downtime). Targets по [docs/quality-targets.ru.md](../docs/quality-targets.ru.md):

- Availability (Airflow UI): **99.5%**.
- CDC end-to-end lag p95: **≤5 минут** от source commit до raw layer.
- Daily DAG completion: **≥99% on-time** (внутри 6-часового SLA window).
- Mart freshness: **≤4 часа** stale для Tier-1 marts (`fct_bookings`, `fct_payments`); ≤24 часов для Tier-2 marts.
- dbt test pass rate: **≥99%** rolling 7 дней; failures пейджат data-engineer on-call.
- RTO (полный warehouse rebuild из CDC + snapshots): **≤24 часов**.
- RPO: **0** для source data (CDC ловит каждый commit); analytical state regenerable.

## 7. Cross-references

### Связанные ADR

Warehouse-архитектура: [0035](../docs/adr/0035-analytics-boundary-cdc.md), [0082](../docs/adr/0082-warehouse-data-layers.md), [0083](../docs/adr/0083-warehouse-star-schema-scd2.md), [0084](../docs/adr/0084-dbt-warehouse-transformations.md), [0085](../docs/adr/0085-airflow-data-pipeline-orchestration.md).

Cost и observability: [0018](../docs/adr/0018-opentelemetry-collector.md), [0030](../docs/adr/0030-load-testing-methodology.md), [0033](../docs/adr/0033-cost-model-methodology.md).

Платформа и инфраструктура: [0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0086](../docs/adr/0086-capacity-planning-baseline.md), [0087](../docs/adr/0087-multi-region-data-residency.md), [0089](../docs/adr/0089-wireguard-mesh-network.md).

Межсервисные контракты: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### Системная документация

- [docs/ARCHITECTURE.ru.md](../docs/ARCHITECTURE.ru.md) — runtime-топология и карта сервисов.
- [docs/DESIGN.ru.md](../docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [docs/ROADMAP.ru.md](../docs/ROADMAP.ru.md) — фазированный план поставки.
- [docs/quality-targets.ru.md](../docs/quality-targets.ru.md) — каталог SLO / SLI / SLA.
- [docs/adr/](../docs/adr/) — полный индекс ADR.
