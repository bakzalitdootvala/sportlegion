# Per-host inventory — what runs on each of the 3 hosts

> **Canonical reference**: every component on every host. If you're confused about "what is where", start here.

**Language:** English · [Русский](per-host-inventory.ru.md)

## TL;DR

**Each of the 3 peer-class hosts runs the FULL stack.** This is **active-active** topology — any host can serve any tenant at any time. Statefull services (Postgres / Vault / etcd / RabbitMQ / ClickHouse / ElasticSearch / MinIO) are clustered with one node per host, requiring all 3 for quorum-based HA.

| Host | Region | WireGuard IP | Public role |
|---|---|---|---|
| **Host A** | EU | `10.0.0.1` | Active for EU users (Cloudflare geo-steered) |
| **Host B** | US | `10.0.0.2` | Active for US users |
| **Host C** | IN | `10.0.0.3` | Active for IN users |

All hosts: 8 vCPU / 32 GB RAM / 400 GB NVMe (RAID 1) / 32 TB bandwidth (per [ADR-0086](adr/0086-capacity-planning-baseline.md)).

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

## What lives on each host (full inventory)

The same components run on **every** host. The table below is the canonical inventory for any single host:

### Application layer (per [ADR-0071](adr/0071-service-decomposition-nine-services.md))

All 9 services run on every host as Docker containers behind Nginx + HAProxy:

| Service | Port (loopback) | Role | ADR |
|---|---|---|---|
| `sportlegion_booking` | 8001 | Transactional core (bookings, catalog, users, tenants, auth) | [0071](adr/0071-service-decomposition-nine-services.md) |
| `sportlegion_bot` | 8002 | Multi-messenger ingress (Telegram + WhatsApp via BSP) | [0094](adr/0094-whatsapp-business-api-bsp.md) |
| `sportlegion_ai` | 8003 | RAG assistant (LangGraph + multi-LLM router with Sarvam) | [0016](adr/0016-rag-as-langgraph-stategraph.md), [0101](adr/0101-multi-region-llm-routing-sarvam.md) |
| `sportlegion_payments` | 8004 | Stripe (EU+US, SEPA across EU) / Razorpay / Cashfree | [0093](adr/0093-india-payment-providers.md) |
| `sportlegion_notifications` | 8005 | Push / email / SMS / WhatsApp / voice fan-out | [0096](adr/0096-push-notification-fallback.md) |
| `sportlegion_search` | 8006 | ElasticSearch primary; per-tenant indexes | [0092](adr/0092-search-engine-elasticsearch-primary.md) |
| `sportlegion_warehouse` | 8007 | Debezium CDC + dbt + Airflow worker | [0103](adr/0103-symmetric-warehouse-distribution.md) |
| `sportlegion_realtime` | 8008 | WebSocket / SSE for live availability + dashboards | [0071](adr/0071-service-decomposition-nine-services.md) |
| `sportlegion_marketing` | 8009 | Campaign orchestration, A/B tests, lifecycle automation | [0107](adr/0107-marketing-service-bounded-context.md) |

Each service runs N Uvicorn workers (typically 4) per host; HAProxy round-robins to them.

### Stateful cluster layer (one node per host; quorum requires all 3)

| Component | Cluster role | ADR |
|---|---|---|
| **Postgres** | 1 of 3 Patroni nodes (1 primary + 2 sync standby; auto-failover via etcd) | [0019](adr/0019-postgres-ha-patroni-etcd.md), [0088](adr/0088-synchronous-replication-postgres.md) |
| **PgBouncer** | Co-located with Postgres on same host (per-database, per-user pools) | [0072](adr/0072-database-per-service.md) |
| **etcd** | 1 of 3 Raft nodes (Patroni leader-election backbone) | [0019](adr/0019-postgres-ha-patroni-etcd.md) |
| **Vault** | 1 of 3 Raft nodes (HashiCorp Vault HA, dynamic creds + PKI) | [0077](adr/0077-secrets-management-vault.md) |
| **RabbitMQ** | 1 of the 3 nodes of the single cluster spanning all hosts (quorum queues, DLX retry, `queue-leader-locator = client-local`) | [0079](adr/0079-rabbitmq-topology.md) |
| **ClickHouse + Keeper** | 1 of 3 cluster nodes (sharded by `tenant_id`, replication factor 2) | [0103](adr/0103-symmetric-warehouse-distribution.md) |
| **ElasticSearch** | 1 of 3 cluster nodes (per-tenant indexes, per-locale analyzers) | [0092](adr/0092-search-engine-elasticsearch-primary.md) |
| **MinIO** | 1 of 3 nodes with site-replication across all three | [0045](adr/0045-object-storage-minio.md) |
| **Loki** | 1 node (operational logs, hot path 30d, MinIO-backed storage) | [0110](adr/0110-log-storage-loki-clickhouse.md) |
| **Qdrant** | 1 node (RAG vector store, per-tenant collections) | [0051](adr/0051-qdrant-usage-patterns.md) |
| **Redis** | host-local cache (per [ADR-0031](adr/0031-active-active-application-deployment.md)) + shared cluster member | [0031](adr/0031-active-active-application-deployment.md) |

### Edge / infra layer (every host)

| Component | Role | ADR |
|---|---|---|
| **Nginx sidecar** | HTTPS edge per service; TLS termination from Cloudflare; per-IP rate limit; structured JSON access log | [0076](adr/0076-edge-architecture-nginx-sidecar.md), [0090](adr/0090-edge-load-balancing-nginx-haproxy.md), [0113](adr/0113-multi-layer-ddos-protection.md) |
| **HAProxy (app-LB)** | Round-robin to Uvicorn workers; per-source-IP abuse stick-table | [0090](adr/0090-edge-load-balancing-nginx-haproxy.md), [0113](adr/0113-multi-layer-ddos-protection.md) |
| **HAProxy (DB-front)** | Patroni-aware writes (`:5000`) / reads (`:5001`) / sync-only reads (`:5002`) | [0090](adr/0090-edge-load-balancing-nginx-haproxy.md) |
| **keepalived** | VIP failover for HAProxy HA (~1s) | [0090](adr/0090-edge-load-balancing-nginx-haproxy.md) |
| **WireGuard** | Encrypted L3 mesh peer; per-peer keys + PSKs | [0089](adr/0089-wireguard-mesh-network.md) |
| **OPA sidecar** | AuthorizationPolicy enforcement; Rego policies pulled from Vault | [0111](adr/0111-zero-trust-security-posture.md) |
| **OTel Collector** | Single telemetry backbone — pipes to Prometheus / Jaeger / Loki / ClickHouse | [0018](adr/0018-opentelemetry-collector.md) |
| **vector.dev** | Log shipper: tails journald + Docker logs → Loki + Grafana Cloud Loki + Backblaze B2 | [0110](adr/0110-log-storage-loki-clickhouse.md) |
| **Vault Agent** | Per-service sidecar pulling dynamic creds + rendering tfvars / configs from Vault | [0077](adr/0077-secrets-management-vault.md) |
| **Cockpit** | Browser-based system management UI (`:9090`, WireGuard interface only) | [0117](adr/0117-operations-dashboard-stack.md) |
| **Debezium connector** | Per source-region CDC reader for local Postgres | [0035](adr/0035-analytics-boundary-cdc.md), [0103](adr/0103-symmetric-warehouse-distribution.md) |
| **Airflow worker** | CeleryExecutor worker (1 per host); RabbitMQ broker on separate vhost | [0085](adr/0085-airflow-data-pipeline-orchestration.md) |
| **fail2ban** | SSH brute-force defence | [0112](adr/0112-host-hardening-firewall-docker.md) |
| **nftables** | Host firewall (deny-by-default) | [0112](adr/0112-host-hardening-firewall-docker.md) |
| **Tailscale subnet router** | Bastion access for operators (admin SSH + dashboards) | [0111](adr/0111-zero-trust-security-posture.md), [0117](adr/0117-operations-dashboard-stack.md) |

### Single-instance only (does NOT run on every host)

A few components run on **one host only** (Host A by default — primary):

| Component | Where | Why single-instance | ADR |
|---|---|---|---|
| **Portainer Server** | Host A | Single source of truth UI for Docker management; agents on all 3 | [0117](adr/0117-operations-dashboard-stack.md) |
| **Airflow Webserver + Scheduler** | Host A | Single scheduler is the simpler pattern; multi-scheduler available if needed at scale | [0085](adr/0085-airflow-data-pipeline-orchestration.md) |
| **Weblate** (when activated) | Host A | Internal admin tool; translation workflow doesn't need HA | [0116](adr/0116-i18n-architecture.md) |

## Why each host runs everything (the active-active rationale)

### What "active-active" means here

**Any user request can land on any host.** Cloudflare geo-steers users to the closest healthy host (EU users → Host A, US → Host B, IN → Host C), but if Host A goes down, EU users seamlessly route to Host B or C. Higher latency for EU users in that case, but **no service interruption**.

This is **only possible** because every host runs every service. If services were partitioned (e.g. "all booking on Host A, all AI on Host B"), single-host failure would take down the whole user flow.

### Why stateful services need ALL 3 hosts (quorum)

Postgres, Vault, etcd, RabbitMQ, ClickHouse Keeper, ElasticSearch all use **Raft / Paxos / similar quorum protocols**. Quorum requires **(N/2)+1 nodes** to agree on any commit:

- 3 nodes → quorum = 2 → can survive 1 failure
- 2 nodes → quorum = 2 → cannot survive any failure (split-brain risk)
- 1 node → no HA at all

That's why we have exactly 3 of each — minimum viable quorum across regions.

### What happens when a host fails

Single-host failure (e.g. Host C in Mumbai goes down):

- **Cloudflare** detects unhealthy origin, stops routing to it (~30s)
- **EU + US users**: unaffected
- **IN users**: routed to Host A or Host B (~120-200ms latency increase)
- **Postgres**: 2 nodes still form quorum; if Host C had primary, Patroni promotes Host A or B (~30s, per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md))
- **etcd / Vault / RabbitMQ / ClickHouse Keeper / ElasticSearch**: 2 nodes still form quorum; cluster operates degraded
- **MinIO**: 2 of 3 nodes; reads continue, writes continue (RF=2 already on remaining nodes)
- **Debezium for IN region**: paused; CDC offset preserved; resumes on host recovery

Two-host failure (Host A + B down, only Host C alive): cluster loses quorum; reads degrade or fail; writes stop. **Recovery requires bringing back at least one of the failed hosts.** This is the documented worst-case mode per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md).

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
| Loki | 0.2 cores | 1-2 GB | 30-50 GB (cache; rest in MinIO) |
| MinIO | 0.3 cores | 1-2 GB | 50-100 GB |
| Qdrant | 0.3 cores | 1-2 GB | 5-15 GB |
| Redis | 0.1 cores | 0.5-1 GB | minimal |
| Edge stack (Nginx + HAProxy + keepalived) | 0.3 cores | 0.5 GB | minimal |
| OPA + OTel + vector.dev + Vault Agent + Cockpit | 0.3 cores | 0.5-1 GB | minimal |
| Airflow worker (1 per host) | 0.2 cores avg | 1-2 GB | minimal |
| **Total reserved** | **~6 cores** | **~28 GB** | **~250-400 GB** |
| **Headroom** | ~2 cores | ~4 GB | RAID 1 = 400 GB usable |

Per [ADR-0086](adr/0086-capacity-planning-baseline.md): triggers for capacity expansion (>70% CPU sustained, >80% disk, replication lag).

## Where data lives (by service, by host)

Per [ADR-0072](adr/0072-database-per-service.md) (database-per-service) + [ADR-0073](adr/0073-multi-tenancy-organization.md) (multi-tenancy) + [ADR-0087](adr/0087-multi-region-data-residency.md) (data residency):

- Each Postgres host has **all per-service databases**: `sportlegion_booking_db`, `sportlegion_payments_db`, etc.
- Each tenant's data is sharded by `home_region` (when activated) — IN tenant data lives primarily on Host C; EU tenant data on Host A; US on Host B
- Catalog data (sport, exercise, locations) is **replicated** across all 3 hosts via outbox bus
- Per-user PII never crosses regions (hard rule)

## Component count summary

- **9** application services × **3** hosts = **27 service instances** (each scales to N Uvicorn workers)
- **1** of each stateful cluster member × **3** hosts = **27 stateful node instances** (Postgres + etcd + Vault + RabbitMQ + ClickHouse + ClickHouse Keeper + ElasticSearch + MinIO + Loki) — though some are co-located (ClickHouse + Keeper bundled)
- **All edge + infra components** × **3** hosts (Nginx + HAProxy + keepalived + WireGuard + OPA + OTel + vector + Vault Agent + Cockpit + Debezium + Airflow worker + fail2ban + nftables + Tailscale subnet router)
- **Single-instance** (Host A only): Portainer Server, Airflow webserver/scheduler, Weblate (when activated)

## See also

- [docs/ARCHITECTURE.md](ARCHITECTURE.md) — runtime topology in full detail
- [docs/stack.md](stack.md) — what each component is + alternatives considered
- [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md) — Postgres HA via Patroni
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
