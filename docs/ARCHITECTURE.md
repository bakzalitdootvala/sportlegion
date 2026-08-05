# Architecture

**Language:** English · [Русский](ARCHITECTURE.ru.md)

> A high-level map of SportLegion's runtime components and how they communicate — the runtime half of a **reference architecture for a multi-regional, multi-tenant SaaS platform**. For the *why* behind individual choices, see the [Architecture Decision Records](adr/). For a deeper look at the domain model and data flows, see [DESIGN](DESIGN.md). For why the deployment is three continents with one machine on each, see [README §The constraints are chosen, not inherited](../README.md#the-constraints-are-chosen-not-inherited).

## System diagram

```mermaid
flowchart TB
    subgraph Clients
        TG[Telegram users]
        KK[WhatsApp Business / Messenger / iMessage<br/>per ADR-0057]
        WEB[Web frontend<br/>future]
    end

    subgraph Edge
        CF[Cloudflare<br/>WAF, DNS, TLS, Geo-LB, Zero-Trust Access]
    end

    subgraph "SportLegion services"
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

    subgraph "Postgres cluster (Patroni HA)"
        PGB[(booking_db)]
        PGP[(payments_db)]
        PGN[(notifications_db)]
        PGS[(search_db)]
        PGW[(warehouse_metadata_db)]
        PGM[(marketing_db)]
        PGR[(realtime_db<br/>optional)]
    end

    subgraph "Other stores"
        RD[(Redis 7<br/>FSM, JWT cache, rate limits)]
        QD[(Qdrant<br/>vector store)]
        CH[(ClickHouse<br/>raw → staging → marts)]
        ES[(ElasticSearch<br/>per-tenant search indexes)]
        S3[(MinIO / S3<br/>uploads, backups)]
        VAULT[(HashiCorp Vault<br/>secrets, PKI, transit)]
    end

    subgraph "Event bus"
        MQ{{RabbitMQ<br/>one cluster across 3 hosts<br/>quorum queues}}
    end

    subgraph External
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
    RT -.optional.-> PGR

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

## Services

Nine cooperating services per [ADR-0071](adr/0071-service-decomposition-nine-services.md), the ninth (`sportlegion_marketing`) added by [ADR-0107](adr/0107-marketing-service-bounded-context.md). Each owns a single bounded context, its own database (per [ADR-0072](adr/0072-database-per-service.md)), and its own deploy lifecycle. Inter-service communication is HTTP-only for sync calls (per [ADR-0002](adr/0002-service-boundaries.md)) and RabbitMQ-only for async events (per [ADR-0078](adr/0078-inter-service-event-taxonomy.md)).

### `sportlegion_booking`

The transactional core. Owns the canonical user / catalog / booking schema, the booking state machine, availability calculation, authentication, RBAC, and tenant lifecycle.

- **Stack:** FastAPI, SQLAlchemy 2.0 async, Alembic, Celery, argon2-cffi, PyJWT, slowapi, hvac (Vault client).
- **Database:** `sportlegion_booking_db` per [ADR-0072](adr/0072-database-per-service.md). Multi-tenant via `tenant_id` on every business table plus Postgres RLS per [ADR-0075](adr/0075-row-level-security.md).
- **Trust boundary:** every incoming request is authenticated (JWT) and authorised (scope check). Internal callers (other services with service-identity JWT per [ADR-0080](adr/0080-service-to-service-auth.md)) go through the same middleware as external clients — no privileged back-channel.

### `sportlegion_bot`

The multi-messenger conversation layer. Telegram first per [ADR-0047](adr/0047-telegram-webhook-ingress.md); WhatsApp Business (via Gupshup BSP) / Facebook Messenger / iMessage adapters per [ADR-0057](adr/0057-multi-messenger-ingress.md), which excludes LINE and Viber as carrying cost without coverage in our geographies. A stateless client of `sportlegion_booking` and `sportlegion_ai`; owns no Postgres tables.

- **Stack:** aiogram 3, httpx, Redis (FSM state + JWT cache), structlog, hvac.
- **Auth:** exchanges messenger-platform login data for a JWT pair (e.g. `POST /v1/auth/telegram`); caches the access token in Redis keyed by `(provider, external_user_id)` and refreshes transparently on 401.
- **Scaling profile:** webhook-driven; throughput follows messenger update rate. Horizontal scaling is adding more workers behind a single webhook endpoint.

### `sportlegion_ai`

A RAG assistant answering questions about services, preparation, contraindications, and recovery, with three-agent pipeline per [ADR-0028](adr/0028-multi-agent-role-decomposition.md) (Retrieval / Synthesis / Safety). Calls into `sportlegion_booking` via read-only tools per [ADR-0026](adr/0026-tool-calling-scope-and-injection-defense.md) and AI Skills per [ADR-0052](adr/0052-ai-skills-above-tools.md).

- **Stack:** FastAPI, LangChain, LangGraph, Qdrant client, chat-provider clients (OpenAI / Anthropic / Google / DeepSeek / xAI / Sarvam per [ADR-0024](adr/0024-multi-provider-chat-model-router.md), [ADR-0101](adr/0101-multi-region-llm-routing-sarvam.md)), Cohere client for reranking only ([ADR-0043](adr/0043-reranker-cohere-with-bge-fallback.md)), structlog, pybreaker, hvac.
- **Pipeline:** the RAG flow is a LangGraph `StateGraph` per [ADR-0016](adr/0016-rag-as-langgraph-stategraph.md) — intent router → domain-filtered retriever → cross-encoder reranker → grounding check → answer generator → safety filter.
- **Resilience:** OpenAI / Qdrant calls are wrapped in circuit breakers with explicit timeouts; failures degrade gracefully to a canned message rather than hanging the caller.
- **Storage:** Qdrant vector index + S3 for source documents. Never reads any Postgres database directly.

### `sportlegion_payments`

Payment-provider integration carved out from booking per [ADR-0071](adr/0071-service-decomposition-nine-services.md) to keep PCI-DSS-relevant code in a smaller compliance scope. Subscription lifecycle, webhook handling, reconciliation jobs, idempotent retries.

- **Stack:** FastAPI, SQLAlchemy 2.0 async, Alembic, Stripe SDK, Razorpay / Cashfree stubs, aio-pika, hvac.
- **Database:** `sportlegion_payments_db`. Append-only payment-intent log; subscriptions table; webhook idempotency table.
- **Provider abstraction** per [ADR-0015](adr/0015-payment-provider-abstraction.md) (Protocol-typed) and [ADR-0068](adr/0068-subscription-billing.md) (subscription).
- **Inbound webhooks:** signature-verified per provider; idempotency keys per [ADR-0005](adr/0005-idempotency-via-sha256-keys.md).

### `sportlegion_notifications`

Fan-out delivery. Subscribes to events from RabbitMQ (`booking.events`, `payment.events`, `subscription.events`, `wearable.events`, `human.handoff.requested`), assembles channel-specific notifications, dispatches via per-platform SDKs.

- **Stack:** FastAPI, SQLAlchemy 2.0 async, Alembic, Jinja2 (templates), firebase-admin, twilio, sendgrid, WhatsApp Business provider client, MSG91 (IN SMS), Exotel (voice), aio-pika, hvac.
- **Database:** `sportlegion_notifications_db`. Template registry, delivery state, bounce log, opt-out registry. Append-only delivery log.
- **Per-platform messaging-window enforcement** (Messenger 24h, WhatsApp Business templates, iMessage user-initiated) per [ADR-0057](adr/0057-multi-messenger-ingress.md).

### `sportlegion_search`

Catalog search and admin global search. ElasticSearch is the primary backend per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md); Postgres FTS (`pg_trgm` + `tsvector`) is retained only as the emergency fallback when the cluster is unavailable.

- **Stack:** FastAPI, SQLAlchemy 2.0 async, Alembic, aio-pika, hvac.
- **Database:** `sportlegion_search_db`. Search indexes (denormalised projections of catalog entities), facet caches, search analytics.
- **Indexing:** consumes domain events from RabbitMQ to keep indexes synced. Periodic full-rebuild jobs orchestrated by Airflow.

### `sportlegion_realtime`

WebSocket / SSE server for live updates: live availability, live class rosters, live admin dashboards. Long-lived connections; subscribes to events; HTTP-fetches initial state from booking on connect.

- **Stack:** FastAPI, websockets, aio-pika, redis, httpx, PyJWT, hvac.
- **Database:** mostly stateless; Redis pub/sub for in-process fanout. Optional `sportlegion_realtime_db` if persistent connection-registry proves necessary.
- **Connection auth:** WebSocket / SSE connection upgrade requires a valid JWT in the `Authorization` header (or as a query parameter for browsers that block headers on WS).

### `sportlegion_warehouse`

The data platform. Debezium consumers pulling CDC from each application database; ClickHouse as the analytical store; dbt for transformations; Airflow for orchestration; Reverse-ETL pipelines that push warehouse-derived data back to operational services via their HTTP APIs.

- **Stack:** clickhouse-connect, dbt-core, dbt-clickhouse, Apache Airflow (CeleryExecutor), great-expectations, FastAPI (operational endpoints), aio-pika, hvac.
- **Layers** per [ADR-0082](adr/0082-warehouse-data-layers.md): `raw` → `staging` → `intermediate?` → `marts` (each a separate ClickHouse database).
- **Star schema with SCD Type 2** per [ADR-0083](adr/0083-warehouse-star-schema-scd2.md).
- **dbt project** per [ADR-0084](adr/0084-dbt-warehouse-transformations.md): `sportlegion_warehouse/dbt/` with models / snapshots / tests / macros / seeds.
- **Airflow DAGs** per [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md): transformation, reverse-ETL, reconciliation, ML, operational categories. Metadata DB in `sportlegion_warehouse_metadata_db`.

### `sportlegion_marketing`

The growth-engineering service, added as the ninth per [ADR-0107](adr/0107-marketing-service-bounded-context.md). Owns campaign decisioning — *what* to send, *to whom*, *when* — and delegates *how* to deliver entirely to `sportlegion_notifications`. Staff-facing and service-facing only; end users never call it directly.

- **Stack:** FastAPI, SQLAlchemy 2.0 async, Alembic, clickhouse-connect (read-only), scipy (A/B significance), aio-pika, hvac.
- **Database:** `sportlegion_marketing_db`. Campaigns, audience definitions plus materialised cohorts, experiments and variant assignments, lifecycle-automation rules, attribution paths, template registry.
- **Analytical reads:** ClickHouse marts owned by `sportlegion_warehouse` per [ADR-0083](adr/0083-warehouse-star-schema-scd2.md), read-only — segmentation and attribution queries. The OPA policy in `ops/security/policies/service_to_service.rego` grants `marketing → warehouse` GET only.
- **Delivery delegation:** publishes `campaign.dispatch.v1`, consumed by `sportlegion_notifications`. Never touches a transport SDK. Frequency capping and quiet hours are decided here; per-channel messaging windows stay in notifications.
- **Experimentation:** sticky-by-user variant assignment, significance via `scipy.stats` with Bonferroni correction for multiple comparisons.

## Storage

Each store owns exactly one responsibility. Per [ADR-0072](adr/0072-database-per-service.md), services are isolated at the database boundary.

| Store | Owner | Purpose |
| --- | --- | --- |
| `sportlegion_booking_db` (Postgres) | `sportlegion_booking` | Users, locations, services, trainers, bookings, audit, tenant lifecycle. Multi-tenant via `tenant_id` + RLS per [ADR-0075](adr/0075-row-level-security.md). |
| `sportlegion_payments_db` (Postgres) | `sportlegion_payments` | Payment intents (append-only), subscriptions, webhook idempotency, reconciliation state. |
| `sportlegion_notifications_db` (Postgres) | `sportlegion_notifications` | Template registry, delivery log (append-only), bounce log, opt-out registry. |
| `sportlegion_search_db` (Postgres) | `sportlegion_search` | Search indexes, facet caches, search analytics. |
| `sportlegion_warehouse_metadata_db` (Postgres) | `sportlegion_warehouse` | Airflow metadata, dbt run artefacts, lineage records. |
| `sportlegion_marketing_db` (Postgres) | `sportlegion_marketing` | Campaigns, audience definitions and materialised cohorts, experiments, automation rules, attribution paths, template registry. Per [ADR-0107](adr/0107-marketing-service-bounded-context.md). |
| `sportlegion_realtime_db` (Postgres, optional) | `sportlegion_realtime` | Connection registry — only if persistent state proves necessary. Default: Redis-only. |
| Redis 7 (cluster) | shared | Ephemeral state: FSM for the bot, JWT cache, rate-limit counters, pub/sub for realtime fanout, idempotency-key cache. |
| RabbitMQ 3.13 (one cluster, one node per host) | shared | Event bus and Celery / Airflow task broker. Quorum queues, DLX + retry exchanges with TTL backoff. Per [ADR-0079](adr/0079-rabbitmq-topology.md). |
| Qdrant | `sportlegion_ai` | Vector embeddings — per-tenant collections per [ADR-0073](adr/0073-multi-tenancy-organization.md). |
| ClickHouse | `sportlegion_warehouse` | Analytical store: `raw` / `staging` / `intermediate` / `marts` databases per [ADR-0082](adr/0082-warehouse-data-layers.md). |
| ElasticSearch | `sportlegion_search` | Primary search backend per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md); 3-node cluster, per-tenant indexes (`sportlegion-{entity}-{tenant_id}`), per-locale analyzers. Postgres FTS retained as legacy emergency fallback. |
| MinIO (S3) | `sportlegion_booking` (write), `sportlegion_ai` (read) | Object store for uploaded documents, user data exports, avatars, off-node backups. Per-tenant prefix isolation. |
| HashiCorp Vault | platform | Secrets, PKI for inter-host mTLS, Transit engine for column encryption per [ADR-0077](adr/0077-secrets-management-vault.md). |

All persistent stores benefit from **per-host RAID 1 disk-level mirroring** per [ADR-0091](adr/0091-disk-reliability-raid1.md), **synchronous Postgres replication** per [ADR-0088](adr/0088-synchronous-replication-postgres.md), and **WireGuard-encrypted transport** for cross-host traffic per [ADR-0089](adr/0089-wireguard-mesh-network.md).

No service has direct access to another service's database. Schema ownership is single-service. Cross-service data exchange happens via HTTP APIs or RabbitMQ events.

### Event bus

`RabbitMQ` carries domain events between services per the taxonomy in [ADR-0078](adr/0078-inter-service-event-taxonomy.md): per-domain topic exchanges (`booking.events`, `payment.events`, `notification.events`, etc.), structured routing keys (`<domain>.<entity>.<action>.<tenant_id>.<location_id>`), versioned JSON envelopes with `event_id` / `correlation_id` / `causation_id`.

Cluster topology per [ADR-0079](adr/0079-rabbitmq-topology.md): **one cluster, three nodes, one per host** — quorum queues with three members, so any single host can be lost without stopping the bus. DLX with TTL-backoff retry queues (5min → 1h → 24h → DLQ). Publishing goes through a **transactional outbox**: the event row is written in the same transaction as the domain write, and a relay publishes it with publisher confirms.

A `booking.confirmed` event fans out to notifications (assembles SMS/push), warehouse (records the fact), search (updates indexes if relevant), realtime (updates live class roster). None of those services know about the others — pure decoupled fan-out.

## Communication patterns

Each flow is matched to a transport chosen for its specific guarantees, not a universal default.

- **Client → API (request/response):** HTTPS with a JWT access token in `Authorization: Bearer <token>`. Refresh tokens are HTTP-only cookies on the web and Redis-cached opaque strings for the bot. Covers most operations.
- **Client ← API (server push):** Server-Sent Events on selected endpoints (AI ingestion status, streaming LLM answers, admin dashboard live events). Long-lived bidirectional flows go to `sportlegion_realtime` over WebSocket.
- **Service-to-service synchronous:** HTTPS with a service-identity JWT per [ADR-0080](adr/0080-service-to-service-auth.md) (`sub=spiffe://sportlegion.internal/service/{name}`, scoped claims, 5-minute TTL, audience-restricted). The receiving service applies the same auth middleware as for user JWTs; authorisation by JWT scopes.
- **Service-to-service across hosts:** TLS termination at each host's nginx sidecar per [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md); mTLS between sidecars on different hosts using Vault PKI-issued certificates per [ADR-0080](adr/0080-service-to-service-auth.md).
- **Inbound webhooks:** Telegram / WhatsApp Business / Messenger / iMessage post to dedicated endpoints with signature headers. Payment providers (Stripe, Razorpay, Cashfree) post to HMAC-signed endpoints. Wearables (Strava, Garmin, WHOOP, Polar) post via OAuth 2.0 callback flows.
- **Async events:** domain events flow through the RabbitMQ topology described above. Celery (also on RabbitMQ) runs scheduled / retryable tasks. Airflow uses a separate RabbitMQ vhost (`airflow`) to keep its internal traffic isolated from application events.
- **CDC:** Debezium connectors stream Postgres WAL changes from each application database into RabbitMQ → ClickHouse via warehouse consumers. No application-level coupling between source services and the warehouse.

## Observability

Every service emits three correlated signals, tied together by a shared `trace_id` so a single click in Grafana can pivot from a metric spike to the relevant log lines and the trace of the exact request that caused them. Per [ADR-0018](adr/0018-opentelemetry-collector.md).

### Signals

- **Structured logs** via `structlog` in JSON, enriched with `request_id`, `user_id` (or `service_caller`), `tenant_id`, `correlation_id`, and `trace_id` through `structlog-contextvars`.
- **Prometheus metrics** on `/metrics` — RED (rate / errors / duration) per HTTP route, USE (utilisation / saturation / errors) per resource, and business counters (bookings by status, RAG cache hit rate, LLM spend, notification delivery success, search query latency).
- **OpenTelemetry traces** with W3C Trace-Context propagation across all nine services, exported to Jaeger. Auto-instrumentation covers FastAPI, SQLAlchemy, Redis, httpx, aiogram, aio-pika, websockets; manual spans mark business events.

### Stack

- **OpenTelemetry Collector** runs on each host as a sidecar, receiving OTLP from the local services and forwarding metrics, logs, and traces to their respective backends.
- **Prometheus** scrapes `/metrics` endpoints.
- **Loki** stores structured logs.
- **Jaeger** stores distributed traces.
- **Grafana** is the single UI — dashboards, explore, alerting.
- **Langfuse** captures LLM-specific traces for `sportlegion_ai`: per-generation prompt and response, token counts, cost, model parameters, user feedback. Correlated with Jaeger via shared `trace_id`.

Dashboards are planned as versioned JSON under `ops/grafana/`, provisioned at Grafana startup. Nothing is there yet — the directory arrives with Phase 0 ([ROADMAP](ROADMAP.md)), alongside the stack that would emit the metrics.

## Alerting

Prometheus Alertmanager routes alerts to multiple channels based on severity:

- **Critical** (service down, booking 5xx rate, replication failure, payment-webhook lag, DLQ size threshold): email + Telegram + Discord, with a 15-minute repeat interval until the alert resolves.
- **Warning** (replication lag, cache hit rate degradation, error budget burn, RabbitMQ queue depth and outbox-relay lag, dbt-test failures): Telegram + Discord.
- **Info** (deploys, daily business counters, dbt-build success): aggregated into a daily email digest.

Every critical alert carries a `runbook_url` label pointing to `docs/runbooks/`. A runbook exists before the alert is merged.

## Edge and delivery

Two layers of edge per [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md): Cloudflare at the public boundary, Nginx sidecars per service on each host.

### Cloudflare (public edge)

- **DNS proxied through Cloudflare** hides origin IPs and terminates public TLS. Origin-side TLS uses Cloudflare Origin CA certificates.
- **WAF** rejects OWASP-class attacks (SQLi, RCE probes, path traversal) at the edge. Rate-limiting rules cap booking-creation, AI-query, and payment endpoints per-IP and per-authenticated-user.
- **CDN** caches static assets and selected public `GET` endpoints with short TTLs and automatic bypass on `Authorization` headers.
- **Load Balancer with geo-steering** distributes traffic among the origin pools on the three hosts. Per-tenant custom domains (`booking.dynamoclub.ru` → tenant `dynamo`) supported via DNS records and per-tenant origin certificates.
- **Zero-Trust Access** wraps internal surfaces (Grafana, Jaeger, Prometheus, Airflow webserver, Vault UI) with email whitelist plus multi-factor authentication.

### Per-host edge stack (Nginx → HAProxy → Uvicorn)

Per [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md) and [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md), each host runs a two-layer edge with HAProxy HA:

- **Nginx (HTTPS edge)**: TLS termination from Cloudflare with Cloudflare Origin Certificates mounted via Vault Agent; Cloudflare-IP allowlist blocks bypass attempts; real-IP forwarding via `CF-Connecting-IP`; security headers; per-host rate limiting as second layer beyond Cloudflare edge.
- **HAProxy (application LB)**: receives from Nginx, routes by path to the correct service's Uvicorn worker pool; health-checks each upstream; slow-start and connection draining on graceful shutdown; **HA via keepalived + floating VIP** — primary HAProxy + backup HAProxy on each host with VIP failover within ~1 second.
- **HAProxy DB-front** (separate listener on `:5000` and `:5001`): polls Patroni REST API to identify current Postgres primary, routes write traffic accordingly; replica routing on `:5001`. PgBouncer per [ADR-0072](adr/0072-database-per-service.md) sits on each Postgres host.
- **Uvicorn workers**: 1-16 per service per worker-count budget in [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md); managed via systemd; per-route tuning (long timeouts and `proxy_buffering off` for AI streaming; WebSocket upgrade for realtime).
- **mTLS for inter-host calls** using Vault PKI-issued certificates per [ADR-0080](adr/0080-service-to-service-auth.md), enforced at the Nginx-to-Nginx layer for all cross-host service-to-service traffic.

## Deployment topology

**Three peer-class hosts** in three different regions per [ADR-0086](adr/0086-capacity-planning-baseline.md) (8 vCPU / 32 GB RAM / 400 GB NVMe / 32 TB bandwidth each) provide geographic diversity, Patroni-quorum support, and active-active traffic per [ADR-0031](adr/0031-active-active-application-deployment.md). The **EU host is primary** in Phase A per [ADR-0087](adr/0087-multi-region-data-residency.md). All three hosts are **peers** (no witness asymmetry); each runs the full software stack.

**One machine per continent is the constraint the rest of this topology answers to**, and it is chosen rather than inherited ([README §The constraints are chosen, not inherited](../README.md#the-constraints-are-chosen-not-inherited)). A region here contains exactly one host, so there is no local peer to fail over to and **high availability can only come from a quorum stretched across 80–200 ms links**. That single fact is why five separate components — Postgres, etcd, Vault, ElasticSearch and RabbitMQ — are each a three-member quorum spanning all three hosts rather than a locally-redundant cluster per region, why they share one partition rule (minority stops, majority continues), and why event publishing goes through a transactional outbox so that the majority-acknowledgement wait lands on a background relay instead of a user request. Reading any one of those decisions in isolation makes it look like over-engineering; they are the same decision, applied five times.

**Inter-host transport** is over a **WireGuard mesh** on private subnet `10.0.0.0/24` per [ADR-0089](adr/0089-wireguard-mesh-network.md). All cross-host traffic — Postgres replication, etcd Raft, Vault Raft, RabbitMQ clustering and quorum-queue replication, MinIO site replication, mTLS-wrapped service calls — flows over WireGuard. Public-WAN ports for these protocols are firewalled closed.

**Disk-level reliability** per [ADR-0091](adr/0091-disk-reliability-raid1.md): each host uses **mdadm software RAID 1** across two NVMe drives. Single-drive failure does not trigger Patroni failover.

Each host runs:

- **All nine application services**, each as a unit (container or systemd service) with its own Nginx + Uvicorn workers
- **A Patroni-managed Postgres node** participating in the shared HA cluster (one host serves as primary at any given time)
- **A RabbitMQ node** — one of the three members of the single stretched cluster, per [ADR-0079](adr/0079-rabbitmq-topology.md)
- **A Vault node** participating in the three-node Raft cluster per [ADR-0077](adr/0077-secrets-management-vault.md)
- **An ElasticSearch node** participating in the three-node search cluster per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md)
- **PgBouncer sidecar** on each Postgres host (per [ADR-0072](adr/0072-database-per-service.md) clarification)
- **HAProxy + keepalived + VIP** per [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md) for application LB and Postgres primary discovery
- **OpenTelemetry Collector** as a sidecar
- **An etcd member** for Patroni quorum (full 3-node etcd, no witness)
- **Cloudflare Tunnel daemon** for hidden internal services (Vault UI, etc.)
- **Vault Agent** per service for secrets templating

The warehouse stack (ClickHouse, Airflow webserver/scheduler/workers/triggerer) lives on a designated host (or a fourth dedicated warehouse host as scale requires) — analytical workload is decoupled from transactional traffic.

### Postgres high availability

The cluster is managed by Patroni on top of a 3-node etcd quorum per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md). Multiple databases (one per service per [ADR-0072](adr/0072-database-per-service.md)) live on the same physical Patroni cluster but are isolated at the database, user, schema, and PgBouncer-pool level.

Under normal conditions, the primary host holds the leader lease; the other hosts stream WAL. When the primary fails, Patroni promotes a replica within ~15-30 seconds; PgBouncer (which reads the current leader from Patroni's REST API) redirects all per-database connection pools transparently.

Backups run on a non-primary node via WAL-G or pgBackRest, scheduled per-database for selective restore capability.

### RabbitMQ cluster

Per [ADR-0079](adr/0079-rabbitmq-topology.md), there is **one** RabbitMQ cluster with **one node on each of the three hosts** — the same shape as etcd, Vault and ElasticSearch. Quorum queues have three members and acknowledge a publish once two have persisted it, so any one host can be lost without interrupting the bus.

There are **no federation links**: a single cluster means every node already sees every exchange and queue, and cross-host propagation is a queue binding rather than configuration. Services connect to their host-local node with the other two as failover; `queue-leader-locator = client-local` keeps each queue's leader on the host that declared it, so a queue whose publisher and consumer are both in Europe does not pay a Mumbai round-trip. Partition policy is `pause_minority` — a minority-side node stops serving rather than diverging, which matches what Postgres already does under `ANY 2` synchronous commit.

### Build and delivery

Images are built once per service and pushed to GitHub Container Registry; each host pulls the same image tags. Rolling deploy script per [ADR-0031](adr/0031-active-active-application-deployment.md) updates services one host at a time with health-check gating between rolls. Cloudflare Load Balancer drains the host being updated; after the deploy completes and health checks pass, traffic is restored.

## Further reading

- [Architecture Decision Records](adr/) — the reasoning behind each non-trivial choice (one hundred and eighteen and counting).
- [DESIGN](DESIGN.md) — domain model, data flows, invariants.
- [ROADMAP](ROADMAP.md) — phase-by-phase plan.
- [CONTRIBUTING](../CONTRIBUTING.md) — how to develop locally and open a pull request.
