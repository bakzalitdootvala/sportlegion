# Per-host inventory — что работает на каждом из 3 хостов

> **Канонический reference**: каждый компонент на каждом хосте. Если запутался "что где" — начни отсюда.

**Язык:** [English](per-host-inventory.md) · Русский

## TL;DR

**Каждый из 3 peer-class хостов запускает ВЕСЬ stack целиком.** Это **active-active** топология — любой хост может обслужить любого tenant в любой момент. Stateful сервисы (Postgres / Vault / etcd / RabbitMQ / ClickHouse / ElasticSearch / MinIO) кластеризованы по одной ноде на каждом хосте; для quorum-based HA нужны все 3.

| Хост | Регион | WireGuard IP | Public роль |
|---|---|---|---|
| **Host A** | EU | `10.0.0.1` | Active для EU юзеров (Cloudflare geo-steering) |
| **Host B** | US | `10.0.0.2` | Active для US юзеров |
| **Host C** | IN | `10.0.0.3` | Active для IN юзеров |

Все хосты: 8 vCPU / 32 GB RAM / 400 GB NVMe (RAID 1) / 32 TB bandwidth (per [ADR-0086](adr/0086-capacity-planning-baseline.md)).

## Architecture diagram

```mermaid
flowchart TB
    subgraph Cloudflare ["☁️ Cloudflare Edge"]
        CF["Geo-steering · DDoS scrubbing · WAF · Turnstile CAPTCHA<br/>Mumbai · Frankfurt · Ashburn PoPs"]
    end

    subgraph WG ["🔐 WireGuard mesh — 10.0.0.0/24"]
        direction LR

        subgraph HostA ["🇪🇺 Host A — 10.0.0.1 (EU)"]
            direction TB
            HA_App["Application layer<br/>9× services<br/>(Uvicorn workers)"]
            HA_State["Stateful cluster<br/>Postgres · etcd · Vault<br/>RabbitMQ · ClickHouse<br/>ElasticSearch · MinIO · Loki"]
            HA_Edge["Edge / infra<br/>Nginx · HAProxy · keepalived<br/>OPA · OTel · Vector · Cockpit"]
        end

        subgraph HostB ["🇺🇸 Host B — 10.0.0.2 (US)"]
            direction TB
            HB_App["Application layer<br/>9× services<br/>(Uvicorn workers)"]
            HB_State["Stateful cluster<br/>Postgres · etcd · Vault<br/>RabbitMQ · ClickHouse<br/>ElasticSearch · MinIO · Loki"]
            HB_Edge["Edge / infra<br/>Nginx · HAProxy · keepalived<br/>OPA · OTel · Vector · Cockpit"]
        end

        subgraph HostC ["🇮🇳 Host C — 10.0.0.3 (IN)"]
            direction TB
            HC_App["Application layer<br/>9× services<br/>(Uvicorn workers)"]
            HC_State["Stateful cluster<br/>Postgres · etcd · Vault<br/>RabbitMQ · ClickHouse<br/>ElasticSearch · MinIO · Loki"]
            HC_Edge["Edge / infra<br/>Nginx · HAProxy · keepalived<br/>OPA · OTel · Vector · Cockpit"]
        end

        HostA <-.->|"Patroni replication<br/>etcd Raft<br/>Vault Raft<br/>RabbitMQ clustering<br/>ClickHouse Keeper<br/>MinIO site replication"| HostB
        HostB <-.-> HostC
        HostC <-.-> HostA
    end

    subgraph OffHost ["🔒 Off-host (tamper-resistant)"]
        GC["Grafana Cloud Loki<br/>(log archive · 30d)"]
        B2["Backblaze B2<br/>Object Lock 30d / 7y<br/>(security audit trail)"]
    end

    CF -->|HTTPS to closest healthy host| HostA
    CF -->|HTTPS| HostB
    CF -->|HTTPS| HostC

    HostA -->|vector.dev shipper| GC
    HostA --> B2
    HostB --> GC
    HostB --> B2
    HostC --> GC
    HostC --> B2
```

## Что живёт на каждом хосте (full inventory)

Те же компоненты на **каждом** хосте. Таблица ниже — canonical inventory для одного хоста:

### Application layer (по [ADR-0071](adr/0071-service-decomposition-nine-services.md))

Все 9 сервисов работают на каждом хосте как Docker containers за Nginx + HAProxy:

| Service | Port (loopback) | Роль | ADR |
|---|---|---|---|
| `sportlegion_booking` | 8001 | Транзакционное ядро (бронирования, каталог, юзеры, tenants, auth) | [0071](adr/0071-service-decomposition-nine-services.md) |
| `sportlegion_bot` | 8002 | Multi-messenger ingress (Telegram + WhatsApp via BSP) | [0094](adr/0094-whatsapp-business-api-bsp.md) |
| `sportlegion_ai` | 8003 | RAG-ассистент (LangGraph + multi-LLM router с Sarvam) | [0016](adr/0016-rag-as-langgraph-stategraph.md), [0101](adr/0101-multi-region-llm-routing-sarvam.md) |
| `sportlegion_payments` | 8004 | Stripe (EU+US, SEPA по всему EU) / Razorpay / Cashfree | [0093](adr/0093-india-payment-providers.md) |
| `sportlegion_notifications` | 8005 | Push / email / SMS / WhatsApp / voice fan-out | [0096](adr/0096-push-notification-fallback.md) |
| `sportlegion_search` | 8006 | ElasticSearch primary; per-tenant indexes | [0092](adr/0092-search-engine-elasticsearch-primary.md) |
| `sportlegion_warehouse` | 8007 | Debezium CDC + dbt + Airflow worker | [0103](adr/0103-symmetric-warehouse-distribution.md) |
| `sportlegion_realtime` | 8008 | WebSocket / SSE для live availability + dashboards | [0071](adr/0071-service-decomposition-nine-services.md) |
| `sportlegion_marketing` | 8009 | Campaign orchestration, A/B tests, lifecycle automation | [0107](adr/0107-marketing-service-bounded-context.md) |

Каждый сервис запускает N Uvicorn workers (типично 4) на хост; HAProxy round-robin'ит к ним.

### Stateful cluster layer (одна нода на хост; для quorum нужны все 3)

| Component | Cluster роль | ADR |
|---|---|---|
| **Postgres** | 1 из 3 Patroni нод (1 primary + 2 sync standby; auto-failover через etcd) | [0019](adr/0019-postgres-ha-patroni-etcd.md), [0088](adr/0088-synchronous-replication-postgres.md) |
| **PgBouncer** | Со-локализован с Postgres на том же хосте (per-database, per-user pools) | [0072](adr/0072-database-per-service.md) |
| **etcd** | 1 из 3 Raft нод (Patroni leader-election backbone) | [0019](adr/0019-postgres-ha-patroni-etcd.md) |
| **Vault** | 1 из 3 Raft нод (HashiCorp Vault HA, dynamic creds + PKI) | [0077](adr/0077-secrets-management-vault.md) |
| **RabbitMQ** | 1 из 3 нод единого кластера на все хосты (quorum queues, DLX retry, `queue-leader-locator = client-local`) | [0079](adr/0079-rabbitmq-topology.md) |
| **ClickHouse + Keeper** | 1 из 3 cluster нод (sharded by `tenant_id`, replication factor 2) | [0103](adr/0103-symmetric-warehouse-distribution.md) |
| **ElasticSearch** | 1 из 3 cluster нод (per-tenant indexes, per-locale analyzers) | [0092](adr/0092-search-engine-elasticsearch-primary.md) |
| **MinIO** | 1 из 3 нод с site-replication между всеми тремя | [0045](adr/0045-object-storage-minio.md) |
| **Loki** | 1 нода (operational logs, hot path 30d, MinIO-backed storage) | [0110](adr/0110-log-storage-loki-clickhouse.md) |
| **Qdrant** | 1 нода (RAG vector store, per-tenant collections) | [0051](adr/0051-qdrant-usage-patterns.md) |
| **Redis** | host-local cache (per [ADR-0031](adr/0031-active-active-application-deployment.md)) + shared cluster member | [0031](adr/0031-active-active-application-deployment.md) |

### Edge / infra layer (на каждом хосте)

| Component | Роль | ADR |
|---|---|---|
| **Nginx sidecar** | HTTPS edge per service; TLS termination from Cloudflare; per-IP rate limit; structured JSON access log | [0076](adr/0076-edge-architecture-nginx-sidecar.md), [0090](adr/0090-edge-load-balancing-nginx-haproxy.md), [0113](adr/0113-multi-layer-ddos-protection.md) |
| **HAProxy (app-LB)** | Round-robin к Uvicorn workers; per-source-IP abuse stick-table | [0090](adr/0090-edge-load-balancing-nginx-haproxy.md), [0113](adr/0113-multi-layer-ddos-protection.md) |
| **HAProxy (DB-front)** | Patroni-aware writes (`:5000`) / reads (`:5001`) / sync-only reads (`:5002`) | [0090](adr/0090-edge-load-balancing-nginx-haproxy.md) |
| **keepalived** | VIP failover для HAProxy HA (~1s) | [0090](adr/0090-edge-load-balancing-nginx-haproxy.md) |
| **WireGuard** | Encrypted L3 mesh peer; per-peer keys + PSKs | [0089](adr/0089-wireguard-mesh-network.md) |
| **OPA sidecar** | AuthorizationPolicy enforcement; Rego policies pulled from Vault | [0111](adr/0111-zero-trust-security-posture.md) |
| **OTel Collector** | Single telemetry backbone — pipes к Prometheus / Jaeger / Loki / ClickHouse | [0018](adr/0018-opentelemetry-collector.md) |
| **vector.dev** | Log shipper: tails journald + Docker logs → Loki + Grafana Cloud Loki + Backblaze B2 | [0110](adr/0110-log-storage-loki-clickhouse.md) |
| **Vault Agent** | Per-service sidecar pulling dynamic creds + rendering tfvars / configs from Vault | [0077](adr/0077-secrets-management-vault.md) |
| **Cockpit** | Browser-based system management UI (`:9090`, WireGuard interface only) | [0117](adr/0117-operations-dashboard-stack.md) |
| **Debezium connector** | Per source-region CDC reader для local Postgres | [0035](adr/0035-analytics-boundary-cdc.md), [0103](adr/0103-symmetric-warehouse-distribution.md) |
| **Airflow worker** | CeleryExecutor worker (1 на хост); RabbitMQ broker на отдельном vhost | [0085](adr/0085-airflow-data-pipeline-orchestration.md) |
| **fail2ban** | SSH brute-force defence | [0112](adr/0112-host-hardening-firewall-docker.md) |
| **nftables** | Host firewall (deny-by-default) | [0112](adr/0112-host-hardening-firewall-docker.md) |
| **Tailscale subnet router** | Bastion access для operators (admin SSH + dashboards) | [0111](adr/0111-zero-trust-security-posture.md), [0117](adr/0117-operations-dashboard-stack.md) |

### Single-instance only (НЕ на каждом хосте)

Несколько компонентов работают **только на одном хосте** (Host A по дефолту — primary):

| Component | Где | Почему single-instance | ADR |
|---|---|---|---|
| **Portainer Server** | Host A | Single source of truth UI для Docker management; agents на всех 3 | [0117](adr/0117-operations-dashboard-stack.md) |
| **Airflow Webserver + Scheduler** | Host A | Single scheduler — простой паттерн; multi-scheduler available если нужно at scale | [0085](adr/0085-airflow-data-pipeline-orchestration.md) |
| **Weblate** (когда активирован) | Host A | Internal admin tool; translation workflow не требует HA | [0116](adr/0116-i18n-architecture.md) |

## Почему каждый хост запускает всё (active-active rationale)

### Что значит "active-active" здесь

**Любой user request может приземлиться на любой хост.** Cloudflare geo-steering направляет юзеров к ближайшему здоровому хосту (EU юзеры → Host A, US → Host B, IN → Host C), но если Host A падает, EU юзеры seamlessly роутятся на Host B или C. Higher latency для EU юзеров в этом случае, но **service не прерывается**.

Это **возможно только** потому что каждый хост запускает каждый сервис. Если бы сервисы были partitioned (например "весь booking на Host A, весь AI на Host B"), single-host failure уносил бы весь user flow.

### Почему stateful сервисы требуют ВСЕ 3 хоста (quorum)

Postgres, Vault, etcd, RabbitMQ, ClickHouse Keeper, ElasticSearch — все используют **Raft / Paxos / similar quorum protocols**. Quorum требует **(N/2)+1 нод** для согласия на любой commit:

- 3 ноды → quorum = 2 → переживёт 1 failure
- 2 ноды → quorum = 2 → не переживёт никакого failure (split-brain risk)
- 1 нода → нет HA вообще

Поэтому у нас ровно по 3 каждого — minimum viable quorum across regions.

### Что происходит при падении хоста

Single-host failure (например Host C в Mumbai упал):

- **Cloudflare** detects unhealthy origin, перестаёт routing (~30s)
- **EU + US юзеры**: не affected
- **IN юзеры**: routed на Host A или Host B (~120-200ms latency increase)
- **Postgres**: 2 ноды всё ещё form quorum; если Host C был primary, Patroni promotes Host A или B (~30s, per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md))
- **etcd / Vault / RabbitMQ / ClickHouse Keeper / ElasticSearch**: 2 ноды всё ещё form quorum; cluster operates degraded
- **MinIO**: 2 из 3 нод; reads continue, writes continue (RF=2 already на remaining nodes)
- **Debezium для IN region**: paused; CDC offset preserved; resumes on host recovery

Two-host failure (Host A + B down, только Host C alive): cluster теряет quorum; reads degrade или fail; writes останавливаются. **Recovery требует bring back at least one of the failed hosts.** Это документированный worst-case mode per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md).

## Resource usage per host (rough)

Workload distribution across 8 vCPU / 32 GB RAM:

| Component | CPU (typical) | RAM (typical) | Disk (typical) |
|---|---|---|---|
| 9× services (Uvicorn workers) | 1.5-3 cores | 4-6 GB | 1 GB (logs only) |
| Postgres + PgBouncer | 1-2 cores | 8-12 GB (shared_buffers + work_mem) | 50-100 GB (per-service DBs) |
| ClickHouse | 1-2 cores | 4-6 GB | 80-150 GB (warehouse + logs) |
| ElasticSearch | 0.5-1 core | 4-8 GB | 30-50 GB |
| RabbitMQ | 0.2-0.5 cores | 1-2 GB | 5-10 GB |
| Vault | 0.1 cores | 0.5 GB | 1 GB |
| etcd | 0.1 cores | 0.3 GB | 1 GB |
| Loki | 0.2 cores | 1-2 GB | 30-50 GB (cache; rest в MinIO) |
| MinIO | 0.3 cores | 1-2 GB | 50-100 GB |
| Qdrant | 0.3 cores | 1-2 GB | 5-15 GB |
| Redis | 0.1 cores | 0.5-1 GB | minimal |
| Edge stack (Nginx + HAProxy + keepalived) | 0.3 cores | 0.5 GB | minimal |
| OPA + OTel + vector.dev + Vault Agent + Cockpit | 0.3 cores | 0.5-1 GB | minimal |
| Airflow worker (1 на хост) | 0.2 cores avg | 1-2 GB | minimal |
| **Total reserved** | **~6 cores** | **~28 GB** | **~250-400 GB** |
| **Headroom** | ~2 cores | ~4 GB | RAID 1 = 400 GB usable |

Per [ADR-0086](adr/0086-capacity-planning-baseline.md): triggers для capacity expansion (>70% CPU sustained, >80% disk, replication lag).

## Где живут данные (по сервису, по хосту)

По [ADR-0072](adr/0072-database-per-service.md) (database-per-service) + [ADR-0073](adr/0073-multi-tenancy-organization.md) (multi-tenancy) + [ADR-0087](adr/0087-multi-region-data-residency.md) (data residency):

- На каждом Postgres-хосте лежат **все per-service базы**: `sportlegion_booking_db`, `sportlegion_payments_db` и т.д.
- Данные каждого tenant'а шардируются по `home_region` (когда активировано) — данные IN-tenant'ов живут преимущественно на Host C; EU-tenant'ов — на Host A; US — на Host B
- Catalog-данные (sport, exercise, locations) **реплицируются** на все 3 хоста через outbox bus
- Per-user PII никогда не пересекает регионы (жёсткое правило)

## Сводка по числу компонентов

- **9** application-сервисов × **3** хоста = **27 service instances** (каждый масштабируется до N Uvicorn workers)
- **1** каждого stateful cluster member × **3** хоста = **27 stateful node instances** (Postgres + etcd + Vault + RabbitMQ + ClickHouse + ClickHouse Keeper + ElasticSearch + MinIO + Loki) — хотя некоторые co-located (ClickHouse + Keeper bundled)
- **Все edge + infra компоненты** × **3** хоста (Nginx + HAProxy + keepalived + WireGuard + OPA + OTel + vector + Vault Agent + Cockpit + Debezium + Airflow worker + fail2ban + nftables + Tailscale subnet router)
- **Single-instance** (только Host A): Portainer Server, Airflow webserver/scheduler, Weblate (когда активирован)

## См. также

- [docs/ARCHITECTURE.ru.md](ARCHITECTURE.ru.md) — runtime topology в полной детали
- [docs/stack.ru.md](stack.ru.md) — что каждый компонент делает + alternatives considered
- [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md) — Postgres HA через Patroni
- [ADR-0031](adr/0031-active-active-application-deployment.md) — active-active framing
- [ADR-0086](adr/0086-capacity-planning-baseline.md) — per-host capacity baseline
- [ADR-0089](adr/0089-wireguard-mesh-network.md) — WireGuard mesh
- [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md) — edge load balancer topology
- [ADR-0091](adr/0091-disk-reliability-raid1.md) — RAID 1 disk reliability
- [ADR-0103](adr/0103-symmetric-warehouse-distribution.md) — symmetric warehouse distribution
- [ADR-0110](adr/0110-log-storage-loki-clickhouse.md) — log storage + off-host archive
- [ADR-0111](adr/0111-zero-trust-security-posture.md) — zero-trust posture
- [ADR-0112](adr/0112-host-hardening-firewall-docker.md) — host hardening + firewall
- [ADR-0117](adr/0117-operations-dashboard-stack.md) — Cockpit + Portainer + Grafana operator stack
