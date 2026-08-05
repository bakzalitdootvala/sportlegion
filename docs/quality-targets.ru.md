# Quality Targets — каталог SLO / SLI / SLA

**Язык:** [English](quality-targets.md) · Русский

> Цели по reliability, latency, security и data-quality, которые SportLegion спроектирован достигать. Это aspirational baselines, выведенные из публичных commitment'ов ведущих платформ (Apple, Google, Stripe, Cloudflare, AWS) и адаптированные под sport-health домен SportLegion. SLO в этом документе — **внутренние targets**; SLA — **внешние commitment'ы** (потенциально документируемые в tenant-контрактах при коммерциализации). Runbook-ответы на нарушения — в [docs/runbooks/](runbooks/).

## Определения

- **SLI (Service Level Indicator)** — измеримая метрика (например, "99.5% запросов выполняются < 200 ms")
- **SLO (Service Level Objective)** — внутренний target для SLI ("commit на минимум 99.95% availability")
- **SLA (Service Level Agreement)** — внешний commitment, обычно с consequences (refunds, credits) при нарушении
- **Error budget** — `(1 - SLO)` за окно; budget допустимых отказов до того как SLO под угрозой
- **Burn rate** — текущий темп потребления error budget; если выше 1× — на пути нарушить SLO до конца окна

Этот документ трекает **SLO** в первую очередь — внутренние commitment'ы, drive'ящие engineering-приоритеты. SLA — подмножество, становящееся formal customer commitment'ами при коммерциализации.

---

## 1. Availability targets

Per-service availability на rolling 30-day окнах. Tier'ы по criticality сервиса.

### Tier 1 — User-facing transactional surfaces

Прямо влияют на customer experience. Target соответствует AWS S3 / Stripe API public commitments.

| Сервис | SLO | Эквивалентный downtime / 30 дней | Эквивалент / год |
|---|---|---|---|
| `sportlegion_booking` API | **99.99%** | 4 m 19 s | 52 m 36 s |
| `sportlegion_payments` API + webhook ingestion | **99.99%** | 4 m 19 s | 52 m 36 s |
| `sportlegion_realtime` connection acceptance | **99.95%** | 21 m 36 s | 4 h 22 m |
| `sportlegion_bot` Telegram webhook ingest | **99.95%** | 21 m 36 s | 4 h 22 m |

### Tier 2 — User-facing read-only surfaces

Latency-sensitive чтения; некоторая degradation допустима под нагрузкой.

| Сервис | SLO | Эквивалент / 30 дней |
|---|---|---|
| `sportlegion_search` query API | **99.95%** | 21 m 36 s |
| `sportlegion_ai` RAG query API | **99.9%** | 43 m 12 s |
| Catalog read endpoints (`/v1/services`, `/v1/locations`, `/v1/sports`) | **99.99%** | 4 m 19 s |

### Tier 3 — Internal / batch surfaces

Не customer-facing; час-длинные outages recoverable.

| Сервис | SLO | Эквивалент / 30 дней |
|---|---|---|
| `sportlegion_warehouse` (Airflow / dbt jobs successful run) | **99.5%** | 3 h 36 m |
| `sportlegion_notifications` template-send (per-channel) | **99.9%** | 43 m 12 s |
| Admin surfaces (`/v1/admin/*`) | **99.5%** | 3 h 36 m |

### Composite SLO

End-to-end booking flow (user requests → confirmed booking) требует нескольких сервисов в critical path: bot → booking → payments → notifications. Composite availability:

- **End-to-end booking confirmation success rate: 99.9%** (с допуском transient failures и retries)
- **No data loss in path: 100%** (RPO = 0 для всего persistent state согласно [ADR-0088](adr/0088-synchronous-replication-postgres.md))

---

## 2. Recovery targets

### RTO — Recovery Time Objective

Сколько времени система может быть недоступна в worst case.

| Failure mode | RTO target | Mechanism |
|---|---|---|
| **Postgres primary host failure** | **≤ 30 s** | Patroni-managed automatic failover согласно [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md) |
| **Single application service crash on one host** | **≤ 10 s** | systemd auto-restart + Cloudflare LB health check removal |
| **Single application service crash across all hosts** | **≤ 60 s** | Cross-host failover; investigate via runbook |
| **RabbitMQ node failure** | **≤ 30 s** | Quorum queues согласно [ADR-0079](adr/0079-rabbitmq-topology.md) — automatic failover |
| **Vault node failure** | **≤ 60 s** | Raft re-election; existing cached tokens valid through outage |
| **Cloudflare Origin Certificate expiry** | **≤ 30 m** | Vault-templated cert rotation; alert at 30 days remaining |
| **Whole-region outage (1 of 3 hosts)** | **≤ 60 s** | Active-active: traffic routes to remaining 2 hosts |
| **Whole-region outage (2 of 3 hosts simultaneously)** | **≤ 4 h** | Manual recovery; restore from backup or failover host |
| **Catastrophic data loss requiring backup restore** | **≤ 4 h** | Documented restore drill from latest backup (RPO = backup interval) |
| **Cold-start from off-site backups** | **≤ 24 h** | Worst case: rebuild infrastructure from off-site backups + Terraform |

Эти targets aligned с public Stripe HA documentation (~30 s automatic failover) и превышают AWS RDS Multi-AZ defaults.

### RPO — Recovery Point Objective

Сколько data loss допустимо.

| Data class | RPO target | Mechanism |
|---|---|---|
| **All Postgres data** (booking, payments, notifications, search, warehouse_metadata, realtime) | **0 (zero)** | Synchronous replication согласно [ADR-0088](adr/0088-synchronous-replication-postgres.md); committed writes durable на минимум 3 копиях |
| **RabbitMQ persistent messages** | **≤ 5 s** | Quorum queues с publisher confirms согласно [ADR-0079](adr/0079-rabbitmq-topology.md) |
| **MinIO object storage** | **≤ 60 s** | Site replication across hosts |
| **Vault secrets** | **0 (zero)** | Raft consensus; majority of nodes durably stored before commit |
| **ClickHouse warehouse data** | **≤ 5 m** | CDC source of truth in Postgres (RPO=0); warehouse — derived; loss recoverable replay'ем |

**Rationale для RPO=0 на Postgres:** sport-health домен — wearable activity data, contraindications, medical_attention_tier, audit logs of safety-critical decisions — не может tolerate any data loss без compromising user safety или compliance posture. См. [ADR-0088](adr/0088-synchronous-replication-postgres.md) для policy detail.

### Backup retention и restore drills

| Backup tier | Retention | Restore drill cadence |
|---|---|---|
| **Hot** (последние 7 дней) | 7 дней | Monthly automated drill в staging environment |
| **Warm** (8-30 дней) | 30 дней | Quarterly drill |
| **Cold** (31-365 дней) | 1 год | Annual drill |
| **Off-site** (защита от single-cloud incidents) | 1 год | Annual drill |

Restore drills mandatory operational milestones — claim "у нас есть бэкапы" без periodic restore drills unverified. Failed drills триггерят immediate runbook investigation.

---

## 3. Latency targets

Latency-sensitive endpoint'ы имеют explicit p50 / p95 / p99 / p99.9 targets. Эти align с conventions popularised Google's "The Tail at Scale" и adopted Stripe / Shopify-class platforms.

### Booking core (`sportlegion_booking`)

| Endpoint class | p50 | p95 | p99 | p99.9 | Notes |
|---|---|---|---|---|---|
| Catalog reads (`/v1/services`, `/v1/locations`, `/v1/sports`) | 30 ms | 100 ms | 200 ms | 500 ms | Cacheable; CDN-edge cached для anonymous reads |
| Availability lookup (`/v1/availability/slots`) | 50 ms | 150 ms | 300 ms | 1 s | p99 target согласно [DESIGN.md](DESIGN.ru.md) `< 200 ms at 100 RPS` validated |
| Booking create / confirm | 100 ms | 300 ms | 500 ms | 1.5 s | Включает synchronous payment-intent creation |
| Auth (`/v1/auth/login`) | 100 ms | 200 ms | 400 ms | 1 s | argon2id verification dominates p50 |
| Self-service (`/v1/me/*`) | 50 ms | 150 ms | 300 ms | 800 ms | |

### Payments (`sportlegion_payments`)

| Endpoint class | p50 | p95 | p99 | p99.9 |
|---|---|---|---|---|
| Payment intent creation (booking → payments) | 200 ms | 500 ms | 1 s | 2 s |
| Webhook ingestion `/v1/hooks/{provider}` | 30 ms | 100 ms | 250 ms | 500 ms |

(Provider-side latency excluded; SLO на нашей processing only.)

### AI service (`sportlegion_ai`)

LLM operations имеют inherently high latency. Targets реалистичны для underlying моделей.

| Operation | p50 | p95 | p99 | Notes |
|---|---|---|---|---|
| RAG query end-to-end (intent → retrieval → synthesis → safety) | 1.5 s | 4 s | 8 s | Streaming: first-token-latency tracked отдельно |
| First-token-latency (streaming responses) | 400 ms | 800 ms | 1.5 s | Critical для perceived responsiveness |
| Tool call (read-only catalog tools согласно [ADR-0026](adr/0026-tool-calling-scope-and-injection-defense.md)) | 50 ms | 150 ms | 300 ms | Просто HTTP call к booking |
| Embedding generation per chunk | 30 ms | 100 ms | 250 ms | OpenAI `text-embedding-3-large` |
| Cohere reranker call | 100 ms | 300 ms | 500 ms | Согласно [ADR-0043](adr/0043-reranker-cohere-with-bge-fallback.md) |

### Search service (`sportlegion_search`)

| Endpoint class | p50 | p95 | p99 | Notes |
|---|---|---|---|---|
| Catalog search (`/v1/catalogue/services?q=...`) | 30 ms | 80 ms | 150 ms | Sub-100ms p95 target согласно [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) |
| Admin global search | 50 ms | 150 ms | 300 ms | Cross-entity UNION queries |

### Realtime service (`sportlegion_realtime`)

| Operation | p50 | p95 | p99 |
|---|---|---|---|
| WebSocket / SSE connection upgrade (с JWT validation) | 30 ms | 100 ms | 200 ms |
| Event-to-client fan-out latency | 10 ms | 50 ms | 100 ms |

### Notifications (`sportlegion_notifications`)

| Operation | p50 | p95 | p99 |
|---|---|---|---|
| Event consumed → notification dispatched (in-process) | 100 ms | 500 ms | 1 s |
| End-to-end (event → user receives via channel) | 5 s | 30 s | 60 s |

(End-to-end depends на third-party каналах; SLO на delivery success, не third-party latency.)

### Inter-service S2S RPC latency

| Path | p95 |
|---|---|
| Same-host service-to-service over loopback (rare) | < 5 ms |
| Cross-host service-to-service via nginx + mTLS | < 50 ms |
| Cross-region service-to-service | depends on geographic distance; ~100-200 ms |

---

## 4. Throughput targets

MVP-scale baselines. Phase 20 load-tests validate эти.

| Workload | Target sustained | Target peak (5-min burst) |
|---|---|---|
| Booking creates per hour, platform-wide | 1,000 | 5,000 |
| Catalog reads per second | 200 RPS | 1,000 RPS |
| Availability lookups per second | 100 RPS | 500 RPS |
| RAG queries per minute | 60 | 300 |
| RabbitMQ event publishing per second | 1,000 | 10,000 |
| WebSocket connections per host | 5,000 | 20,000 |
| ClickHouse rows ingested per minute (CDC) | 100,000 | 1,000,000 |

---

## 5. Error budget policy

Каждый Tier-1 сервис имеет 30-day error budget calculated as `(1 - SLO) × 30 days`.

Для 99.99% SLO: error budget = 4 m 19 s downtime per 30 days.

### Burn rate alerts

Согласно [Google SRE Workbook recommendations](https://sre.google/workbook/alerting-on-slos/):

Multi-window multi-burn-rate паттерн из Workbook использует **три** тира, каждый из которых сочетает длинное окно (что триггерит) с коротким (что подтверждает, что прожиг всё ещё идёт — благодаря чему алерт гаснет после восстановления, а не висит). Алерт срабатывает, только когда оба окна превышают порог burn rate.

| Burn rate | Длинное окно | Короткое окно | Сожжено бюджета на момент срабатывания | Severity | Implication |
|---|---|---|---|---|---|
| **14.4×** | 1 час | 5 мин | **2%** | **P1** (immediate page) | Исчерпает 30-day budget за ~2 дня |
| **6×** | 6 часов | 30 мин | **5%** | **P2** (page during business hours) | Исчерпает budget за ~5 дней |
| **1×** | 3 дня | 6 часов | **10%** | **P3** (ticket, review at next stand-up) | Ровно на траектории исчерпать budget к концу окна |

Колонка «сожжено бюджета» — это арифметика, которая обосновывает сам тир: burn rate × (длинное окно ÷ 30 дней). Она не декоративная: именно ради этих процентов оператора поднимают среди ночи, и тир, чей заявленный процент не сходится с собственным умножением, — это порог алерта, срабатывающий не там, где задумано.

Устойчивый темп **ниже 1×** вообще не требует алерта — это и есть определение здоровья, и его место на дашборде, а не в чьём-то пейджере.

### Error budget exhausted

Когда 30-day error budget **исчерпан**:

1. **Feature releases halted** для affected service. Только reliability fixes деплоятся.
2. **Incident review** со всей командой: что consumed budget, was it expected, recovery plan.
3. **SLO review** в конце 30-day окна: должен ли SLO target измениться? was budget слишком tight?

Это core tension в SRE — budget exhaustion forces engineering инвестировать в reliability вместо features. Policy non-negotiable.

---

## 6. Security SLOs

Drawn from public commitment'ов mature security-conscious platforms (Cloudflare, GitHub, AWS).

| Metric | Target | Mechanism |
|---|---|---|
| **Critical CVE remediation time** | ≤ 24 h | Dependency scanning согласно [ADR-0037](adr/0037-dependency-security-and-sbom.md); auto-PR через Renovate |
| **High CVE remediation time** | ≤ 7 days | Same |
| **Medium CVE remediation time** | ≤ 30 days | Same |
| **Internal CA cert rotation** | every 5 years | Согласно [ADR-0080](adr/0080-service-to-service-auth.md) |
| **Service mTLS cert rotation** | every 90 days | Vault PKI auto-rotation; Vault Agent renews at 60-day mark |
| **JWT signing key rotation** | every 90 days | Согласно [ADR-0014](adr/0014-auth-jwt-rotation.md), [ADR-0080](adr/0080-service-to-service-auth.md) |
| **Postgres password rotation** | every 1 hour (dynamic creds) | Vault Database secret engine согласно [ADR-0077](adr/0077-secrets-management-vault.md) |
| **API key rotation (OpenAI, Stripe, etc.)** | every 90 days, manual | Будет описано в `docs/runbooks/secret-rotation.md` |
| **Vault root token usage** | ≤ 1 per quarter, with two-person-rule | Согласно [ADR-0038](adr/0038-secrets-rotation-policy.md) |
| **Audit log lossiness** | 0 events lost | Append-only, replicated, archived согласно [ADR-0011](adr/0011-interaction-log-vs-audit-log.md) |
| **Secrets accidentally committed to git** | 0 | gitleaks scanning в CI; pre-commit hook |
| **Time from incident detection to user notification** | ≤ 24 h для breaches | GDPR Article 34 alignment (Art. 33 — срок для надзорного органа, Art. 34 — для субъектов); runbook |
| **Time from breach detection to regulator notification** | ≤ 72 h | GDPR Article 33; будет описано в `docs/runbooks/data-breach-response.md` |

---

## 7. Data quality SLOs

Для warehouse pipeline ([ADR-0082](adr/0082-warehouse-data-layers.md), [ADR-0083](adr/0083-warehouse-star-schema-scd2.md), [ADR-0084](adr/0084-dbt-warehouse-transformations.md), [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md)).

### Freshness

| Layer | Target freshness | Alert threshold |
|---|---|---|
| `raw_*` tables (CDC) | ≤ 30 s behind Postgres primary | Warning at 1 m, Critical at 5 m |
| `stg_*` models (refreshed hourly) | ≤ 65 m | Warning at 90 m |
| `marts/dim_*` (refreshed daily) | ≤ 25 h | Warning at 26 h |
| `marts/fact_*` (refreshed hourly) | ≤ 65 m | Warning at 90 m |
| `marts/agg_*` (varies by mart) | per-mart documented | per-mart |
| Snapshot dbt-snapshots (SCD-2) | ≤ 16 m для fast snapshots, ≤ 65 m для slow | Warning at 2× target |

### Reconciliation

Согласно [ADR-0083](adr/0083-warehouse-star-schema-scd2.md):

| Reconciliation | Target | Alert threshold |
|---|---|---|
| Daily Postgres-vs-warehouse row count drift | < 0.1% (10 basis points) | Critical at 0.5% |
| Sum-of-amounts drift (revenue, payments) | < 0.01% | Critical at 0.05% |

### dbt test pass rate

| Test category | Target |
|---|---|
| Schema tests (unique, not_null, accepted_values, relationships) | 100% pass |
| Singular tests (custom invariants) | 100% pass |
| dbt-utils / dbt-expectations tests | 100% pass |
| Source freshness checks | 100% pass within freshness window |

Failed test **блокирует dbt build** — policy: "no broken data в marts".

---

## 8. DORA metrics

DevOps Research and Assessment (DORA) метрики согласно Google's State of DevOps Report. SportLegion targets **Elite** tier.

| Metric | Elite tier (DORA) | SportLegion target |
|---|---|---|
| **Deployment frequency** | On-demand (multiple times per day) | Daily releases per service when active development; weekly on stable services |
| **Lead time для changes** | < 1 hour (commit → production) | < 2 hours |
| **Change failure rate** | < 5% | < 5% |
| **Time to restore service** | < 1 hour | < 30 min для transactional services (matches RTO) |

---

## 9. Customer success metrics (when commercial)

Эти становятся релевантными при коммерциализации; recorded здесь как forward-looking targets.

| Metric | Target |
|---|---|
| Notification delivery success rate (across channels) | 99.5% |
| Payment authorisation success rate | 95% (provider-determined floor) |
| Booking conversion rate (search → booking → confirmed) | tracked, not gated |
| AI grounding success rate (queries with cited source) | 95% |
| AI safety verdict — false-positive blocking rate | < 5% (legitimate queries blocked Safety Reviewer'ом) |
| AI safety verdict — false-negative rate (miss rate) | < 0.1% (unsafe content escapes Safety Reviewer) |

---

## 10. Cost SLOs

Sustainability commitments (reference-deployment scope; commercial deployment adjustnет).

| Cost metric | Target |
|---|---|
| Total monthly infrastructure spend (3 hosts + bandwidth + storage) | ≤ $200 |
| Total monthly third-party API spend (OpenAI, Cohere, etc.) at reference-deployment traffic | ≤ $100 |
| Total monthly all-in operational cost | ≤ $300 |
| Cost per AI query (LLM tokens + reranker + embedding) | ≤ $0.05 |

Cost overruns of > 50% trigger investigation согласно [ADR-0033](adr/0033-cost-model-methodology.md).

---

## 11. Как эти targets мониторятся

Каждый SLO выше maps на Prometheus alert rule + Grafana dashboard:

- **Availability SLOs** → uptime checks через blackbox exporter + per-service `/health/live` и `/health/ready` rates 5xx vs 2xx
- **Latency SLOs** → p50/p95/p99 рассчитанный из `http_request_duration_seconds` histogram per route; OpenTelemetry traces для distributed-latency
- **Recovery RTO** → chaos drills (kill a pod, time to recovery); recorded в Grafana annotation
- **RPO** → reconciliation jobs comparing primary vs replica vs warehouse row counts
- **Burn rate** → multi-window multi-burn-rate alerts через Prometheus alerting согласно Google SRE Workbook
- **Security SLOs** → CVE-scanning CI status; secret-rotation timestamps tracked в Vault audit log
- **Data quality SLOs** → dbt test results streamed в Loki; reconciliation drift recorded в Prometheus

Дашборды планируются как версионируемый JSON в `ops/grafana/dashboards/slo/`; директория появляется в Phase 0 ([ROADMAP](ROADMAP.ru.md)) вместе со стеком, который отдаёт эти метрики.

---

## 12. Reviewing и revising targets

Этот документ **review'ится quarterly**:

- **Reduce** targets, которые consistently exceeded by wide margin (gives back error budget для risk-taking)
- **Tighten** targets, которые consistently met с no margin (raises bar)
- **Adjust** targets, которые consistently violated (acknowledge reality + plan investment to reach target)

Targets, нарушаемые два consecutive quarters подряд, триггерят architectural review — либо target unrealistic для текущей архитектуры, либо архитектура требует investment'а.

---

## Дополнительно

- [DESIGN.md](DESIGN.ru.md) — доменная модель, инварианты, потоки данных
- [ARCHITECTURE.md](ARCHITECTURE.ru.md) — runtime topology
- [ADR-0032 — SLO and error-budget policy](adr/0032-slo-and-error-budget-policy.md)
- [ADR-0086 — Capacity planning baseline](adr/0086-capacity-planning-baseline.md)
- [ADR-0087 — Multi-region data residency](adr/0087-multi-region-data-residency.md)
- [ADR-0088 — Synchronous replication policy](adr/0088-synchronous-replication-postgres.md)
- Google SRE Book and Workbook ([sre.google](https://sre.google))
- DORA State of DevOps annual reports
