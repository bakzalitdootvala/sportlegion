# Technology stack — what we use and why

> Reference for SportLegion's technology choices. Each component lists what it does, why it was chosen, and the ADR(s) that govern its use. Read this to understand the *shape* of the platform without reading 100+ ADRs end-to-end.

**Language:** English · [Русский](stack.ru.md)

## How to read this document

This is a **taxonomy**, not a manifesto. For every technology choice we made, we considered alternatives. Each section ends with **"chosen because"** + **"alternatives considered"** + a link to the ADR that captures the full rationale. If you disagree with a choice, the ADR is where to push back.

Scope: production stack as designed. Local development uses simplified variants where noted.

---

## 1. Languages and runtimes

### Python 3.12

The single backend language across all 9 services. Production-ready, mature ecosystem, async-first idiom, strong typing via Pydantic + mypy strict mode.

**Chosen because**: AI/ML ecosystem is overwhelmingly Python; LangChain / LangGraph / Qdrant clients are Python-native; FastAPI is one of the best modern web frameworks.

**Alternatives considered**: Go (better for systems-level work but weak AI/ML ecosystem), TypeScript/Node.js (good for some services but split codebase across two languages), Rust (excellent for performance-critical paths but premature for 9 cooperating services).

### uv (package manager + virtualenv)

Replaces pip + venv + poetry combo with one fast tool. Per-service dependencies in `pyproject.toml` with `[project.optional-dependencies]` extras.

**Chosen because**: 10-100× faster than pip; strict lockfile (`uv.lock`); first-class workspace support.

---

## 2. Web framework and request handling

### FastAPI ≥0.115

Async web framework for all REST APIs. Pydantic-native, OpenAPI auto-generation, dependency injection.

**Chosen because**: contract-first development matches our [ADR-0070](adr/0070-inter-service-contracts-openapi.md) policy; async aligns with high-concurrency I/O-bound workload (DB queries, HTTP calls, LLM streams); Pydantic schema validation at boundary.

**Alternatives considered**: Litestar (newer, smaller community), Starlette (lower-level), Django REST Framework (sync-first, more batteries but heavier).

### Uvicorn (ASGI server)

Production ASGI server running FastAPI. Multiple workers per service, behind HAProxy (per [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md)).

**Chosen because**: standard ASGI runner, fast, integrates with Granian/Hypercorn alternatives if needed later.

### Pydantic ≥2.9 + pydantic-settings ≥2.6

Data validation + typed settings. Used everywhere — request bodies, response schemas, configuration, event schemas.

**Chosen because**: V2 is dramatically faster than V1 (Rust core); strict typing aligns with mypy-strict policy; settings load from env + Vault references seamlessly.

---

## 3. Datastores

### PostgreSQL (primary)

**Per-service database** in shared cluster (per [ADR-0072](adr/0072-database-per-service.md)). High-availability via Patroni (per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md)). Synchronous replication for RPO=0 (per [ADR-0088](adr/0088-synchronous-replication-postgres.md)). Row-Level Security for multi-tenancy (per [ADR-0073](adr/0073-multi-tenancy-organization.md), [ADR-0075](adr/0075-row-level-security.md)).

**Chosen because**: ACID guarantees; rich type system (uuid, jsonb, citext, range types, EXCLUDE constraints); RLS for tenant isolation at DB layer; mature operational story; works for OLTP across all our services.

**Alternatives considered**: MySQL (weaker constraint semantics, no EXCLUDE USING gist), CockroachDB (CockroachDB Labs licence concerns, overkill at the reference deployment's scale), YugabyteDB (immature operational tooling).

### Patroni 4.1.2 + etcd

Postgres HA control plane. Leader election via etcd Raft. Auto-failover under 30 seconds (per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md)).

**Chosen because**: industry-standard Postgres HA; etcd quorum is well-understood; cleaner than repmgr/Stolon.

### PgBouncer

Connection pooler in front of Postgres. Transaction-pooling mode. Co-located on Postgres host (not app host) per [ADR-0072](adr/0072-database-per-service.md).

**Chosen because**: massive performance win (Postgres is process-per-connection; PgBouncer multiplexes); native to Postgres ecosystem.

**Alternatives considered**: PgCat (newer, less battle-tested), Odyssey (Yandex; less community).

### ClickHouse (warehouse)

Columnar OLAP database. Distributed cluster across 3 hosts, sharded by tenant_id (per [ADR-0103](adr/0103-symmetric-warehouse-distribution.md)). Stores marts + long-term log archive (per [ADR-0110](adr/0110-log-storage-loki-clickhouse.md)).

**Chosen because**: 10-20× compression for analytical data; sub-second queries on billions of rows; SQL-grade analytics; affordable storage for 7-year compliance retention.

**Alternatives considered**: BigQuery (vendor lock + cost), Snowflake (same), DuckDB (single-node, not cluster), TimescaleDB (Postgres-extension, not as fast for pure analytics), Druid (operational complexity).

### ClickHouse Keeper

Embedded coordination service for ClickHouse cluster. Replaces ZooKeeper dependency.

**Chosen because**: native to ClickHouse, simpler ops than separate ZK cluster.

### Redis ≥5.2

Two roles per [ADR-0031](adr/0031-active-active-application-deployment.md):

- **Host-local**: cache (booking availability, RAG retrieval results)
- **Shared cross-host**: FSM state, refresh-token blocklist, distributed rate limit counters, OPA decision cache

**Chosen because**: ubiquitous, fast, simple data model; sub-millisecond ops; well-understood failure modes.

**Alternatives considered**: KeyDB (multi-threaded fork; project momentum unclear), Dragonfly (newer; promising but less mature).

### Qdrant

Vector database for RAG corpus. Per-tenant collections (per [ADR-0051](adr/0051-qdrant-usage-patterns.md)).

**Chosen because**: Rust-based, fast, good filter+vector hybrid search, per-collection isolation aligns with multi-tenancy; gRPC + REST APIs.

**Alternatives considered**: Weaviate (heavier, GraphQL-first), Milvus (more complex deployment), pgvector (Postgres extension; weaker for high-cardinality vector workloads), Pinecone (managed, vendor lock-in).

### ElasticSearch ≥8.15

Primary search engine. Per-tenant indexes, per-locale analyzers (English / French / German / Italian / Hindi + Russian for diaspora), 3-node cluster (per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md), supersedes [ADR-0056](adr/0056-search-infrastructure-admin-catalogue.md)).

**Chosen because**: industry-standard search engine; mature multi-tenancy patterns; rich analyzer ecosystem; faceted search is first-class; index aliases for zero-downtime reindex.

**Licence**: taken under **AGPLv3**, one of the three licences ElasticSearch is offered under (AGPLv3 / ELv2 / SSPL). Stock ElasticSearch runs as a separate process behind our own API, so the §13 network-copyleft obligation does not reach this repository, and no ELv2-gated feature is used — see [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) for the reasoning and the two conditions that would flip the choice.

**Alternatives considered**: OpenSearch (Apache 2.0, Linux Foundation governance; a real migration project rather than a drop-in swap — the two forked at 7.10 and have diverged), Typesense (lighter, less powerful at scale), Meilisearch (lighter, weaker for complex queries), Algolia (managed; cost + vendor lock-in), Vespa (powerful but operationally complex).

### MinIO (object storage)

S3-compatible object storage. Replicated across all 3 hosts via site-replication. Hosts: documents (waivers, certificates), profile photos, AI corpus, dbt artifacts, log archives.

**Chosen because**: S3-compatible API works with every cloud SDK; self-hosted (no vendor lock-in); replication built-in; MinIO Operator for management.

**Alternatives considered**: Ceph (too heavy for our scale), SeaweedFS (less mature), AWS S3 (vendor lock-in for this deployment).

---

## 4. Messaging and event-driven

### RabbitMQ

Event bus + Celery broker. Per-domain topic exchanges with structured routing keys (per [ADR-0017](adr/0017-rabbitmq-event-bus.md), [ADR-0078](adr/0078-inter-service-event-taxonomy.md), [ADR-0079](adr/0079-rabbitmq-topology.md)). Quorum queues, DLX retry, transactional outbox for publishing. One cluster with a node on each of the three hosts — no federation.

**Chosen because**: AMQP 0.9.1 maturity; topic exchange pattern fits our event taxonomy cleanly; quorum queues stretched across the three hosts survive the loss of any one of them; Celery integration for background jobs.

**Alternatives considered**: Kafka (overkill for our message rates; operational complexity higher), NATS JetStream (newer, less mature), Redis Streams (single-purpose, less flexible), AWS SQS+SNS (vendor lock-in).

### Celery (with librabbitmq broker)

Distributed task queue for background work. Used in booking (idempotency cleanup), payments (reconciliation), AI (offline embedding generation), warehouse (Airflow worker).

**Chosen because**: matches our async-Python paradigm; battle-tested; integrates with RabbitMQ broker.

**Alternatives considered**: Dramatiq (simpler but less mature), arq (Redis-only, lighter), Celery 5+ (we use it; no real alternative at this maturity).

---

## 5. AI / ML stack

### LangChain ≥0.3 + LangGraph ≥0.2

LangChain handles retrievers, prompts, output parsers. LangGraph handles stateful agent orchestration (per [ADR-0016](adr/0016-rag-as-langgraph-stategraph.md), [ADR-0022](adr/0022-langchain-langgraph-role-split.md)).

**Chosen because**: standard for production RAG pipelines; state-graph pattern matches our multi-agent decomposition (per [ADR-0028](adr/0028-multi-agent-role-decomposition.md)); active community.

**Alternatives considered**: LlamaIndex (more retrieval-focused, less orchestration), Haystack (alternative; less momentum), CrewAI / AutoGen (rejected per [ADR-0055](adr/0055-no-crewai-no-autogen.md) — too high-level abstraction).

### Multi-provider LLM router (Anthropic · OpenAI · Google · DeepSeek · xAI · Sarvam)

Per [ADR-0024](adr/0024-multi-provider-chat-model-router.md) + [ADR-0101](adr/0101-multi-region-llm-routing-sarvam.md):

- **Anthropic Claude** — primary for reasoning, long-context, tool-use
- **OpenAI GPT-5.6** (Sol / Terra / Luna) — secondary, embeddings, batch API for offline workloads
- **Sarvam AI** — Indic-language router target (auto-detected via lingua-language-detector)

**Chosen because**: provider redundancy (no single-vendor lock); routing by capability/cost/region/language; Sarvam adds India-resident inference.

### Cohere Rerank + BGE-Reranker (fallback)

Cohere primary for reranking; self-hosted BGE-reranker as fallback (per [ADR-0043](adr/0043-reranker-cohere-with-bge-fallback.md)).

### Microsoft Presidio

PII redaction at LLM egress (per [ADR-0100](adr/0100-pii-redaction-presidio.md)). Presidio's built-in country recognisers are enabled for our jurisdictions (`IN_AADHAAR`, `IN_PAN`, `IN_GSTIN`, `IN_VOTER`, `IN_PASSPORT`, `IT_FISCAL_CODE`, `IT_VAT_CODE`, `DE_TAX_ID`, `DE_ID_CARD`); Indian phones are a `PhoneRecognizer` region setting, not a custom recogniser. Only `IN_IFSC`, `IN_PIN_CODE` and `FR_NIR` are written by hand. Hindi NER via AI4Bharat IndicNER.

### OCR: Tesseract baseline + cloud-vision fallback

Per [ADR-0042](adr/0042-ocr-tesseract-baseline-cloud-fallback.md). Self-hosted Tesseract for routine OCR; cloud LLM-vision (Anthropic/OpenAI vision) for harder documents.

### Wearable integrations

Strava, Garmin, WHOOP, Polar via OAuth (per [ADR-0064](adr/0064-wearables-integration.md)).

---

## 6. Edge / network

### Cloudflare

L3/4/7 edge: CDN, DDoS scrubbing, WAF, bot detection, rate limiting (per [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md), [ADR-0113](adr/0113-multi-layer-ddos-protection.md)). Mumbai PoP since 2025 expansion.

**Chosen because**: 500 Tbps DDoS scrub capacity unmatched; free tier generous; Pro tier ($25/mo per zone) when justified.

### Nginx (HTTPS edge per host)

Terminates TLS, applies per-IP rate limits, routes to HAProxy backend (per [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md), [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md)).

**Chosen because**: best-in-class HTTPS edge (HTTP/2, HTTP/3, QUIC); mature security headers; structured-JSON access log integrates with Loki.

### HAProxy (app + DB-front load balancer)

Two HAProxy instances per host:

- **App LB**: round-robin to Uvicorn workers; per-service backends; per-source-IP abuse stick-table
- **DB-front**: Patroni-aware routing — `:5000` writes to current primary, `:5001` reads from replicas, `:5002` sync-only replicas

**Chosen because**: native L4/L7 health-checks against Patroni REST API; stick-table memory-efficient abuse tracking; HTTP/2.

### keepalived

VIP failover for HAProxy HA (per [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md)). Floating virtual IP; ~1s failover.

### WireGuard (inter-host mesh)

Encrypted L3 overlay between 3 hosts on `10.0.0.0/24` (per [ADR-0089](adr/0089-wireguard-mesh-network.md)). Per-peer keys + PSKs. All inter-host traffic (Postgres replication, etcd Raft, Vault Raft, RabbitMQ clustering, MinIO replication, ClickHouse Keeper) flows through it.

**Chosen because**: kernel-mode performance; simple to operate; encryption mandatory not optional.

**Alternatives considered**: Tailscale / Headscale / Nebula / IPsec / OpenVPN — all rejected for fixed 3-host topology where we want full control of the PSK chain.

---

## 7. Security and identity

### HashiCorp Vault

Secrets management + dynamic credentials (per [ADR-0077](adr/0077-secrets-management-vault.md)). 3-node Raft cluster.

Engines used:

- **KV v2** — static secrets (third-party API keys, signing keys)
- **Database** — dynamic Postgres credentials (per [ADR-0115](adr/0115-database-role-design.md))
- **PKI** — mTLS certificate issuance for service-to-service (per [ADR-0080](adr/0080-service-to-service-auth.md))
- **Transit** — encryption-as-a-service for column-level encryption

**Chosen because**: industry-standard secrets management; dynamic creds eliminate static-password attack surface; integrated PKI removes need for separate cert manager; HA story is clean.

### Open Policy Agent (OPA)

Standalone sidecar enforcing AuthorizationPolicy (per [ADR-0111](adr/0111-zero-trust-security-posture.md)). Policies in Rego, in `ops/security/policies/*.rego`. Default deny + fail-closed.

**Chosen because**: declarative policies are auditable as artefacts; centralises authorisation logic out of service code; standalone (no service mesh required per [ADR-0081](adr/0081-service-mesh-not-adopted.md)).

### Microsoft Presidio (PII redaction)

See section 5 (AI/ML).

### Argon2id (password hashing)

OWASP-recommended password hash. Used for user authentication via `argon2-cffi`.

### JWT (PyJWT[crypto])

Short-lived access tokens (15min) + rotating refresh tokens (per [ADR-0014](adr/0014-auth-jwt-rotation.md)). Service-to-service JWTs at 5-min TTL with SPIFFE-compliant `sub` (per [ADR-0080](adr/0080-service-to-service-auth.md) amended).

### nftables (host firewall)

Per-host firewall (per [ADR-0112](adr/0112-host-hardening-firewall-docker.md)). Deny-by-default. Per-port + per-source-IP allow-lists for cluster member IPs.

### fail2ban

SSH brute-force defence + recidive jail (per [ADR-0112](adr/0112-host-hardening-firewall-docker.md)).

### Tailscale (operator SSH bastion)

Zero-trust SSH access for production (per [ADR-0111](adr/0111-zero-trust-security-posture.md)). MFA-validated session, command audit trail.

### Cloudflare Turnstile

Privacy-respecting CAPTCHA on signup, password-reset, login-after-failures, scarce-slot booking (per [ADR-0113](adr/0113-multi-layer-ddos-protection.md)).

---

## 8. Observability

### OpenTelemetry Collector

Single telemetry backbone (per [ADR-0018](adr/0018-opentelemetry-collector.md)). All services emit traces/metrics/logs through OTel. Exports to Prometheus / Jaeger / Loki / ClickHouse.

### Prometheus

Metrics scraping. Stores last 30 days locally; long-term in ClickHouse via federation.

### Loki

Log aggregation primary (per [ADR-0110](adr/0110-log-storage-loki-clickhouse.md)). LogQL queries. Storage in MinIO. Per-tenant labels.

### Jaeger

Distributed tracing. Trace IDs from OTel span context.

### Grafana

Single UI for metrics + logs + traces. Dashboards version-controlled in `ops/grafana/dashboards/` (planned).

### structlog (Python)

Structured logging library. Mandatory JSON contract per [ADR-0110](adr/0110-log-storage-loki-clickhouse.md).

---

## 9. Data engineering platform

### Debezium (CDC)

Runs as **Debezium Server**, capturing Postgres WAL changes via logical replication and publishing to per-source-region routing keys on the RabbitMQ topic exchange — `cdc.{region}.{schema}.{table}.{op}` (per [ADR-0035](adr/0035-analytics-boundary-cdc.md), [ADR-0103](adr/0103-symmetric-warehouse-distribution.md)).

### CDC transport: RabbitMQ, not Kafka

The transport between Debezium and the ClickHouse loaders is the **same RabbitMQ** that carries application events — no second broker. ClickHouse consumes it through its table engine named `Kafka`, pointed at RabbitMQ's stream plugin, whose wire protocol it speaks closely enough ([ADR-0035](adr/0035-analytics-boundary-cdc.md)).

The engine's name is the only Kafka in this platform. **Kafka itself is not deployed** — [ADR-0017](adr/0017-rabbitmq-event-bus.md) rejected it as overkill for our message rates.

### dbt (transformations)

Warehouse transformations: staging → intermediate → marts (per [ADR-0084](adr/0084-dbt-warehouse-transformations.md)). `dbt-clickhouse` adapter. Snapshots for SCD Type 2 dimensions (per [ADR-0083](adr/0083-warehouse-star-schema-scd2.md)).

### Apache Airflow

Orchestrator (per [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md)). CeleryExecutor with RabbitMQ broker (separate vhost from operational events). 3 worker nodes (one per host, per [ADR-0103](adr/0103-symmetric-warehouse-distribution.md)).

### Great Expectations

Data quality framework. Used in dbt tests.

---

## 10. Marketing / growth engineering

### sportlegion_marketing service

Ninth platform service (per [ADR-0107](adr/0107-marketing-service-bounded-context.md)). Owns campaign orchestration, audience segmentation, A/B experimentation, lifecycle automation, attribution.

### scipy.stats

Statistical significance for A/B experiments (Bonferroni correction, sequential testing).

### lingua-language-detector

Auto-routes AI conversations between Western LLMs and Sarvam based on detected language (per [ADR-0101](adr/0101-multi-region-llm-routing-sarvam.md)).

---

## 11. Payments

### Stripe (EU + US)

Payment provider for the EU (Paris / Berlin / Rome) and US (LA) locations. Cards, **SEPA Direct Debit** across the three EU locations (per [ADR-0068](adr/0068-subscription-billing.md)), Subscriptions API, Webhooks (per [ADR-0015](adr/0015-payment-provider-abstraction.md)).

### Razorpay (India primary)

India-native; UPI AutoPay first-class; Subscriptions API; PA-CB licence for cross-border (per [ADR-0093](adr/0093-india-payment-providers.md)).

### Cashfree (India secondary)

India backup adapter. Instant payouts. Failover from Razorpay (per [ADR-0093](adr/0093-india-payment-providers.md)).

---

## 12. Notifications

### SendGrid (transactional email)

Email delivery.

### Twilio (SMS non-IN, voice legacy)

SMS for non-Indian destinations.

### MSG91 (SMS India)

India-native SMS with TRAI DLT compliance handled (per [ADR-0095](adr/0095-trai-dlt-sms-msg91.md)).

### WhatsApp Business API via BSP (Gupshup primary)

WhatsApp messaging via Business Solution Provider (per [ADR-0094](adr/0094-whatsapp-business-api-bsp.md)).

### Telegram Bot API (aiogram ≥3.13)

Telegram messenger.

### Firebase Cloud Messaging (FCM)

Android push notifications.

### Apple Push Notification service (APNs)

iOS push notifications.

### Exotel (voice/IVR India)

OTP fallback via voice call (per [ADR-0105](adr/0105-voice-ivr-exotel-fallback.md)).

### Jinja2 (templating)

Cross-channel template rendering.

### phonenumbers (libphonenumber)

E.164 normalisation, including +91 IN.

---

## 13. Storage and packaging

### Docker

All services run in containers. Hardened daemon config (per [ADR-0112](adr/0112-host-hardening-firewall-docker.md)).

### docker-compose

Local-dev orchestration. `ports:` only for public-facing; `expose:` for intra-network.

### RAID 1 (mdadm software)

Per-host disk reliability — 2× NVMe mirrored (per [ADR-0091](adr/0091-disk-reliability-raid1.md)).

### object-lock (B2/S3) — planned

Append-only / immutable storage for log archive (per [ADR-0110](adr/0110-log-storage-loki-clickhouse.md) amendment).

---

## 14. DevOps tooling

### Ansible

Idempotent config management for all 3 hosts (`ops/host/ansible/playbook.yml`).

### Terraform (planned)

Infrastructure provisioning (creating VPS instances).

### GitHub Actions (CI/CD)

Test, lint, build, deploy pipelines.

### Renovate Bot (planned)

Auto-update dependencies via PRs.

---

## 15. Code quality

### ruff (linter + formatter)

Strict ruleset (per `pyproject.toml [tool.ruff]`).

### mypy (strict mode)

Type checker.

### sqlfluff

SQL linter for dbt models + migrations (per [ADR-0114](adr/0114-database-schema-discipline.md)).

### bandit

Security linter (subset not covered by ruff S-codes).

### pip-audit

Dependency vulnerability scanner (per [ADR-0037](adr/0037-dependency-security-and-sbom.md)).

### pytest + pytest-asyncio + pytest-cov

Test runner. Markers: `unit`, `integration`, `e2e`, `slow`.

### testcontainers

Real Postgres / Redis / RabbitMQ / ClickHouse in tests (no mocking of databases).

### schemathesis

OpenAPI contract testing.

### hypothesis

Property-based testing.

### pre-commit

Git hooks for lint + format on commit.

### gitleaks (planned)

Secret scanning in commits.

---

## 16. Frontend (future scope)

### Web frontend — TBD

Likely Next.js / Nuxt / SvelteKit when activated. Currently the platform is API-first via Telegram + WhatsApp + future web.

### Mobile — TBD

Native iOS + Android (Swift / Kotlin) or React Native / Flutter — decision deferred.

---

## 17. Standards and protocols

| Standard | Usage |
|---|---|
| **OpenAPI 3.1** | API contracts ([ADR-0070](adr/0070-inter-service-contracts-openapi.md)) |
| **AMQP 0.9.1** | RabbitMQ wire protocol |
| **gRPC** | Internal — Qdrant client; not used between services (HTTP+JSON preferred per [ADR-0002](adr/0002-service-boundaries.md)) |
| **JSON-LD** | Structured data on public pages (SEO) |
| **JWT (RFC 7519)** | All token-based auth |
| **mTLS (TLS 1.3)** | Service-to-service auth ([ADR-0080](adr/0080-service-to-service-auth.md)) |
| **SPIFFE Identifiers** | Workload identity naming ([ADR-0080](adr/0080-service-to-service-auth.md) amended) |
| **ISO 8601** | Datetime serialisation (UTC always per [ADR-0104](adr/0104-timezone-handling-invariant.md)) |
| **ISO 4217** | Currency codes (USD, EUR, INR, RUB) |
| **ISO 3166-1 / 3166-2** | Country / state codes |
| **BCP 47** | Locale tags (`en-US`, `hi-IN`) |
| **E.164** | Phone number format |
| **IANA TZ database** | Timezone identifiers (`Asia/Kolkata`, `Europe/Paris`) |
| **HSN/SAC 998314** | India GST classification for SaaS ([ADR-0102](adr/0102-gst-oidar-compliance-india.md)) |
| **DPDP Act 2023** | India personal data law ([ADR-0098](adr/0098-dpdp-act-compliance-posture.md)) |
| **GDPR** | EU personal data law ([ADR-0021](adr/0021-compliance-posture.md)) |
| **OWASP ASVS / Top 10** | Web app security baseline ([ADR-0039](adr/0039-web-security-posture.md)) |

---

## 18. What we deliberately do NOT use

| Anti-choice | Why rejected | Source |
|---|---|---|
| **Service mesh** (Istio / Linkerd / Cilium) | Operational complexity for our 9-service / 3-host scale; Vault PKI + JWT + OPA covers same outcomes | [ADR-0081](adr/0081-service-mesh-not-adopted.md) |
| **Kubernetes** | Overkill at the reference deployment's scale; Docker compose + Ansible is sufficient | implied by [ADR-0081](adr/0081-service-mesh-not-adopted.md) |
| **CrewAI / AutoGen** (multi-agent frameworks) | Too high-level abstraction; LangGraph gives explicit control | [ADR-0055](adr/0055-no-crewai-no-autogen.md) |
| **Postgres FTS** as primary search | ElasticSearch is the right tool at multi-tenant + multi-locale scale | [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) supersedes [ADR-0056](adr/0056-search-infrastructure-admin-catalogue.md) |
| **Float for money** | IEEE 754 rounding errors are audit nightmares — bigint minor units | [ADR-0009](adr/0009-pricing-model.md), [ADR-0114](adr/0114-database-schema-discipline.md) |
| **Naive `datetime`** | Timezone-aware UTC always | [ADR-0104](adr/0104-timezone-handling-invariant.md) |
| **`varchar(N)` magic numbers** | `text` + CHECK constraint when length matters | [ADR-0114](adr/0114-database-schema-discipline.md) |
| **`json` type** | `jsonb` always (binary, indexable) | [ADR-0114](adr/0114-database-schema-discipline.md) |
| **`BIGSERIAL` PKs** | UUID v7 (sortable, no info leak, no contention) | [ADR-0020](adr/0020-uuid-v7-primary-keys.md) |
| **Children's data processing** | Universal 18+ age gate eliminates the surface | [ADR-0097](adr/0097-universal-18-plus-age-gate.md) |
| **Direct SSH to public WAN** | Bastion-only via Tailscale/Teleport | [ADR-0111](adr/0111-zero-trust-security-posture.md), [ADR-0112](adr/0112-host-hardening-firewall-docker.md) |
| **Real-money wallets** | Avoids RBI Payment Aggregator licence requirement | [ADR-0093](adr/0093-india-payment-providers.md) |

---

## 19. Cost summary (rough reference scale)

| Category | Monthly cost (USD) |
|---|---|
| 3× Hostinger KVM 8 (8 vCPU/32GB/400GB NVMe/32TB) | ~$150 on a committed term, ~$234 month-to-month — see [cost-model.md](cost-model.md) |
| Cloudflare (Free initially; Pro when needed) | $0–25 per zone |
| Domain registrations | ~$1-2 (annual amortised) |
| LLM API usage (all six providers) | $5–50 (depends on traffic) |
| MSG91 (SMS) | per-message; ~$5–20 expected |
| WhatsApp Business via BSP | per-message; ~$5–30 expected |
| MinIO storage (own VPS disks) | $0 incremental |
| Grafana Cloud Loki (free tier) | $0 (50GB/mo) |
| Backblaze B2 (object-lock log archive) | $1-5 (per ADR-0110 amendment) |
| **Total baseline** | **~$170–280/mo** — the rows above sum to $167 at their minimums and $282 at their maximums, on a committed hosting term. [cost-model.md](cost-model.md) is the authoritative breakdown and puts the realistic steady state at ~$243 |

---

## See also

- [ADR-0001 to ADR-0116](adr/) — full decision rationale for every choice above
- [ARCHITECTURE.md](ARCHITECTURE.md) — runtime topology
- [DESIGN.md](DESIGN.md) — domain model
- [ROADMAP.md](ROADMAP.md) — when each component lands
- [quality-targets.md](quality-targets.md) — SLO / SLI / SLA per component
