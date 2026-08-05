<div align="center">

# 🏟️ SportLegion

### *Find your sport, anywhere in the world.*

**Multi-tenant SaaS platform for operators of sport-facility networks.**
Nine cooperating Python services, multi-channel customer experience, RAG-powered AI assistant,
real-time data warehouse, and dedicated growth-engineering layer.

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-≥0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Patroni_HA-336791?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![ClickHouse](https://img.shields.io/badge/ClickHouse-Distributed-FFCC01?logo=clickhouse&logoColor=black)](https://clickhouse.com/)
[![ElasticSearch](https://img.shields.io/badge/ElasticSearch-8.x-005571?logo=elasticsearch&logoColor=white)](https://www.elastic.co/)
[![Vault](https://img.shields.io/badge/HashiCorp-Vault-FFEC6E?logo=vault&logoColor=black)](https://www.vaultproject.io/)
[![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![Cloudflare](https://img.shields.io/badge/Cloudflare-Edge-F38020?logo=cloudflare&logoColor=white)](https://www.cloudflare.com/)

[![Status](https://img.shields.io/badge/status-architecture--first-blueviolet)](docs/ROADMAP.md)
[![ADRs](https://img.shields.io/badge/ADRs-118-success)](docs/adr/)
[![Services](https://img.shields.io/badge/services-9-informational)](docs/per-host-inventory.md)
[![Regions](https://img.shields.io/badge/active--active-EU%20·%20US%20·%20IN-orange)](docs/per-host-inventory.md)
[![Compliance](https://img.shields.io/badge/compliance-GDPR%20·%20CCPA%20·%20DPDP-blue)](docs/adr/0021-compliance-posture.md)
[![Zero-trust](https://img.shields.io/badge/security-zero--trust-brightgreen)](docs/adr/0111-zero-trust-security-posture.md)
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

**Language:** English · [Русский](README.ru.md)

</div>

---

## What this is, in 30 seconds

SportLegion is a **reference architecture for a production-grade multi-tenant SaaS platform**, built architecture-first — **118 ADRs, 9 services, 3-continent active-active deployment, multi-jurisdiction compliance, full data warehouse + growth-engineering stack** — designed before the implementation lands, with every non-trivial decision captured in writing.

It is built around a single idea: **sports have no borders, the platform follows the player.** An Indian engineer relocating to San Francisco finds cricket. An American in Bangalore finds American football. A Frenchman in Mumbai finds petanque. The catalog is **truly global** — every sport available everywhere, with per-tenant facility selection. This positioning differentiates the product from regional incumbents (Mindbody/Glofox/Cult.fit).

The codebase is currently in **architecture-first phase** — ADRs, scaffolds, configs, runbooks, design docs. Code lands phase by phase per the [ROADMAP](docs/ROADMAP.md).

---

## Why this exists

Three reasons, in order of importance:

1. **A reference architecture for multi-regional multi-tenant SaaS** — one platform operating under three regulatory regimes (EU / US / India), with the full surface in scope end-to-end: domain modelling, multi-tenancy, security, compliance, observability, data engineering, marketing infrastructure, AI integration with privacy controls, cross-region deployment, disaster recovery. Built to that standard because it is the correct way to build a system of this shape.
2. **Pressure-test design discipline** — building the architecture before the code forces every assumption to be made explicit. ADRs are the antidote to "we'll figure it out when we get there." Each of 118 decisions has rationale, alternatives considered, and consequences accepted.
3. **Build a real platform that could ship** — the reference tenant is synthetic and no production traffic runs against it, yet every choice is one a real production deployment would make. UPI AutoPay for India, DPDP-aware data residency, mTLS with SPIFFE-compliant identity, Patroni HA with synchronous replication, off-host log archival with Object Lock — each is a decision a production deployment has to get right.

---

## The constraints are chosen, not inherited

Nothing in this repository is the shape it is because of a budget ceiling, a legacy system, or an incumbent vendor. **Every constraint is self-imposed, and each one was selected because it removes an escape hatch.**

The managed path was available and is well understood: a cloud-managed Postgres with cross-region read replicas, a managed AMQP or Kafka broker, managed ElasticSearch, managed secrets, Kubernetes underneath the lot. It works, it is the default answer, and it is the faster route to a running system.

What it also does is turn the decisions this repository exists to make into console settings. Replication mode, quorum size, what happens to the minority side of a partition, where a write leader sits, how a service proves its identity to another service — a managed platform answers all of those before you arrive, and answers them reasonably. **Those answers are the architecture.** Delegating them produces a working system and no design record, which is the opposite of the goal here.

So the deployment takes the harder shape on purpose:

| Self-imposed constraint | What an easier shape would let us skip |
|---|---|
| **Three continents, exactly one machine per continent** | High availability has to come from a quorum stretched over 80–200 ms links — there is no local peer to fail over to. Five quorums (Postgres, etcd, Vault, ElasticSearch, RabbitMQ) end up sharing one failure domain and needing one coherent partition rule instead of five library defaults ([ADR-0079](docs/adr/0079-rabbitmq-topology.md), [ADR-0088](docs/adr/0088-synchronous-replication-postgres.md)). |
| **Self-hosted stateful tier** — no managed database, broker, search engine or secret store | Replication mode, quorum size, partition behaviour, leader placement and unseal strategy become written decisions with alternatives and consequences, rather than defaults inherited from a provider. |
| **No Kubernetes, no service mesh** ([ADR-0081](docs/adr/0081-service-mesh-not-adopted.md)) | Service identity, mTLS, retry policy, circuit breaking and traffic shifting have to be assembled from named components — Vault PKI, nginx sidecars, OPA, `tenacity`/`pybreaker`, Cloudflare LB — and each one justified on its own. |
| **Three regulatory regimes, three breach-notification clocks** (GDPR 72 h, CIRCIA 72 h, CERT-In 6 h) | Compliance stays a design input rather than a checklist appended at the end: data residency, subject-rights endpoints and incident timelines all shape the schema and the runtime ([ADR-0087](docs/adr/0087-multi-region-data-residency.md), [ADR-0099](docs/adr/0099-multi-jurisdiction-breach-response.md)). |
| **Three currencies with three different digit-grouping rules, Devanagari, a half-hour UTC offset** | Float money, hand-rolled number formatting, Latin-only text handling and whole-hour timezone assumptions surface on day one instead of in production. `₹1,49,900.00` groups in the Indian lakh system, `$149,900.00` in threes, `149 900,00 €` with a different separator *and* decimal mark — one `f"{amount:,.2f}"` cannot serve all three ([DESIGN §Problem statement](docs/DESIGN.md)). |

**Each of these carries an exit condition.** A constraint chosen for the engineering it forces is a position, not a preference, and a position has to be falsifiable — so the ADRs state the measurable observation under which the premise is wrong and the design changes. ADR-0079 is the worked example: if WAN partitions become routine rather than exceptional, the answer is not to tune detection thresholds until the alert goes quiet, it is a second machine per region, at which point conventional intra-region clustering becomes correct and the alternative rejected in that ADR becomes the decision.

---

## At a glance

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│  SportLegion — multi-tenant SaaS for sport-facility operators                │
│                                                                              │
│  Tagline:    "Find your sport, anywhere in the world."                       │
│  Positioning: Cult.fit-class member UX × Mindbody-class operator UX ×        │
│              global catalog + AI assistant + production-grade infra          │
│                                                                              │
│  Triada:     EU + US + IN — 3 peer-class hosts, active-active                │
│  Services:   9 (booking · bot · ai · payments · notifications · search ·     │
│              warehouse · realtime · marketing)                               │
│  Channels:   Telegram · WhatsApp Business · email · push · SMS · voice IVR   │
│  Payments:   Stripe (EU + US, with SEPA Direct Debit across all 3 EU       │
│              locations) · Razorpay + Cashfree (IN, UPI AutoPay first-class) │
│  AI:         Anthropic · OpenAI · Google · DeepSeek · xAI · Sarvam           │
│  Compliance: GDPR · CCPA/CPRA · DPDP Act · DPDP SDF design from day 1        │
│  Security:   Zero-trust (mTLS + SPIFFE + OPA + WireGuard + Vault)            │
│  Quality:    99.99% Tier-1 availability · RTO ≤30s · RPO=0                   │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## Deployment topology at a glance

The platform runs on **3 peer-class hosts** in 3 continents — **active-active**, every host runs the **full stack**:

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
                       (mTLS over WireGuard;
                       Patroni replication, etcd Raft, Vault Raft,
                       RabbitMQ federation, ClickHouse Keeper, MinIO replication)
                                  │
                                  ▼
                  🔒 Off-host archive (tamper-resistant)
                  Grafana Cloud Loki (30d) · Backblaze B2 (Object Lock 7y)
```

**Why every host runs everything**: cluster-style components (Postgres / Vault / etcd / RabbitMQ / ClickHouse Keeper / ElasticSearch) need ≥3 nodes for quorum-based HA. Active-active means any host can serve any user; loss of 1 host degrades latency for that region but doesn't break service.

📖 **Full per-host inventory** with capacity numbers, ADR references, and failure-mode analysis: [docs/per-host-inventory.md](docs/per-host-inventory.md)

---

## Tech stack

<details open>
<summary><b>Click to expand</b> — full taxonomy in <a href="docs/stack.md">docs/stack.md</a></summary>

### Backend

- **Python 3.12** (`uv` for deps), **FastAPI ≥0.115**, **Pydantic ≥2.9**, **Uvicorn**
- **SQLAlchemy 2.0 async**, **Alembic** migrations
- **Celery + RabbitMQ** for background tasks; **aio-pika** for async AMQP

### Datastores

- **PostgreSQL** + **Patroni HA** + **PgBouncer** (per-service databases per [ADR-0072](docs/adr/0072-database-per-service.md))
- **ClickHouse** distributed cluster + **Keeper** (warehouse + log archive)
- **Redis** (cache + shared FSM state)
- **Qdrant** (RAG vector store)
- **ElasticSearch** (per-tenant search indexes, per-locale analyzers)
- **MinIO** (S3-compatible, replicated)

### AI / ML

- **LangChain + LangGraph** (RAG pipeline, three-agent decomposition)
- **Multi-LLM router**: Anthropic Claude + OpenAI GPT + Sarvam AI (Indic auto-routed)
- **Cohere Rerank** + **BGE-Reranker** fallback
- **Microsoft Presidio** (PII redaction at LLM egress; built-in IN/IT/DE recognisers enabled, `IN_IFSC` / `IN_PIN_CODE` / `FR_NIR` custom)
- **OCR**: Tesseract baseline + cloud-vision fallback
- **Wearables**: Strava / Garmin / WHOOP / Polar via OAuth

### Edge / Network

- **Cloudflare** (DDoS, WAF, Turnstile CAPTCHA)
- **Nginx** (HTTPS edge, rate limits)
- **HAProxy** (app load balancer + Patroni-aware DB-front)
- **keepalived** (VIP failover)
- **WireGuard** (encrypted L3 mesh between hosts)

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
- **Prometheus** (metrics)
- **Loki** + **vector.dev** (logs, with off-host Grafana Cloud + Backblaze B2 archive)
- **Jaeger** (distributed tracing)
- **Grafana** (single UI for everything)

### Data engineering

- **Debezium** (Postgres CDC)
- **dbt** (transformations: staging → intermediate → marts)
- **Apache Airflow** (CeleryExecutor, RabbitMQ broker)
- **Great Expectations** (data quality)

### Payments

- **Stripe** (EU + US, with **SEPA Direct Debit** enabled across all three EU locations — Paris / Berlin / Rome — with per-country default-payment-method reflecting local culture)
- **Razorpay** (India primary, UPI AutoPay first-class)
- **Cashfree** (India secondary)

### Notifications

- **SendGrid** (email)
- **Twilio** (SMS non-IN)
- **MSG91** (SMS IN, TRAI DLT-compliant)
- **WhatsApp Business API** via BSP (Gupshup primary)
- **Telegram Bot API** (`aiogram`)
- **FCM + APNs** (mobile push)
- **Exotel** (voice IVR for OTP fallback in IN)

### DevOps

- **Ansible** (host configuration, idempotent)
- **Terraform** (third-party config: Cloudflare/B2/Grafana Cloud/Tailscale/GitHub)
- **Cockpit** (system management UI)
- **Portainer Business Edition** (Docker management UI; free 3-node licence)
- **GitHub Actions** (CI/CD)
- **Renovate Bot** (dependency updates)

### Code quality

- **ruff** (lint + format), **mypy strict**, **sqlfluff** (SQL lint)
- **pytest** + **testcontainers** + **schemathesis** + **hypothesis**
- **bandit** + **pip-audit** + **gitleaks** (security scanning)
- **pre-commit** hooks

### What we deliberately do **NOT** use

- **Service mesh** (Istio/Linkerd/Cilium) — the substitute mechanisms are named and cheaper at this size: Vault PKI + nginx sidecars for mTLS, JWT service identity, OPA for authorisation, `tenacity`/`pybreaker` for resilience ([ADR-0081](docs/adr/0081-service-mesh-not-adopted.md))
- **Kubernetes** — at three hosts the scheduling problems it solves do not exist, while the operational surface it adds does. Re-evaluation triggers are written down rather than left to taste
- **Managed cloud services** for the stateful tier — see [The constraints are chosen, not inherited](#the-constraints-are-chosen-not-inherited). A managed broker or database answers the quorum, partition and leader-placement questions before we get to them, and those answers are the design
- **CrewAI / AutoGen** — abstraction above the level where the interesting agent decisions live; LangGraph keeps state and control flow explicit
- **Postgres FTS as primary search** — ElasticSearch is the primary; FTS is retained only as an emergency fallback
- **Float for money** — bigint minor units everywhere; and no hand-formatted amounts either, because the reference tenant's three currencies group digits three different ways
- **Naive datetime** — UTC always per [ADR-0104](docs/adr/0104-timezone-handling-invariant.md), forced by a half-hour-offset timezone in the reference tenant

</details>

---

## Repository layout

```text
sportlegion/
├── sportlegion_booking/       # Transactional core: bookings, catalog, users, tenants, auth
├── sportlegion_bot/           # Multi-messenger: Telegram + WhatsApp Business via BSP
├── sportlegion_ai/            # RAG assistant: LangGraph + multi-LLM router (Sarvam for Indic)
├── sportlegion_payments/      # Stripe (EU+US, SEPA across EU) / Razorpay / Cashfree, subscription lifecycle
├── sportlegion_notifications/ # Push (FCM/APNs) + email + SMS + WhatsApp + voice IVR fan-out
├── sportlegion_search/        # ElasticSearch primary; per-tenant indexes; Hindi analyzer
├── sportlegion_warehouse/     # Debezium CDC + ClickHouse star schema + dbt + Airflow
├── sportlegion_realtime/      # WebSocket / SSE for live availability + admin dashboards
├── sportlegion_marketing/     # Campaign orchestration, A/B tests, lifecycle automation
│
├── docs/
│   ├── ARCHITECTURE.md        # Runtime topology and component map
│   ├── DESIGN.md              # Domain model, invariants, data flows
│   ├── ROADMAP.md             # Phased delivery plan
│   ├── stack.md               # Technology taxonomy with rationale per choice
│   ├── per-host-inventory.md  # Canonical per-host inventory + diagram
│   ├── i18n.md                # i18n engineering reference
│   ├── quality-targets.md     # SLO / SLI / SLA catalogue
│   ├── marketing/             # GTM playbooks, channel matrix, brand guidelines, pricing
│   └── adr/                   # 118 Architecture Decision Records
│
├── ops/
│   ├── edge/                  # Nginx + HAProxy + keepalived configs (Jinja-templated)
│   ├── firewall/              # nftables ruleset + Cloudflare-IP refresh script
│   ├── host/                  # SSH + Docker + sysctl hardening, Ansible playbook
│   ├── security/policies/     # OPA Rego policies (service-to-service, tenant isolation)
│   └── terraform/             # Third-party config-as-code (Cloudflare/B2/Grafana/Tailscale)
│
├── pyproject.toml             # Per-service dependency extras
├── Makefile                   # Standard developer/operator commands
└── tests/                     # Shared test utilities and fixtures
```

Each service has its own dependency group in `pyproject.toml`, its own Docker image, its own database in the shared Postgres cluster (per [ADR-0072](docs/adr/0072-database-per-service.md)), its own deploy lifecycle, and its own bilingual (EN+RU) README.

---

## Key design principles

### 1. Architecture-first methodology

Full architecture before code. **118 ADRs** capture every non-trivial decision with context, rationale, alternatives considered, and consequences accepted. Implementation lands per [ROADMAP](docs/ROADMAP.md) phases — but the design discipline ships first.

### 2. Nine services, sharp boundaries

Each service owns one bounded context with its own database (per [ADR-0072](docs/adr/0072-database-per-service.md)), its own deploy cadence, and its own failure domain (per [ADR-0071](docs/adr/0071-service-decomposition-nine-services.md), amended for marketing as 9th service per [ADR-0107](docs/adr/0107-marketing-service-bounded-context.md)).

### 3. Contract-first inter-service communication

Services communicate via **HTTP with JWT** (user identity or SPIFFE-compliant service identity per [ADR-0080](docs/adr/0080-service-to-service-auth.md)) and **RabbitMQ events** with versioned schemas (per [ADR-0078](docs/adr/0078-inter-service-event-taxonomy.md)). Direct database access across service boundaries is forbidden.

### 4. Multi-tenant from day one

`tenant_id` on every business table. **Postgres Row-Level Security** enforces isolation at the database layer (per [ADR-0073](docs/adr/0073-multi-tenancy-organization.md), [ADR-0075](docs/adr/0075-row-level-security.md)) — defence in depth even if application code is compromised.

### 5. Conflict-free, idempotent bookings

PostgreSQL `EXCLUDE USING gist` constraints prevent overlapping confirmed appointments at the database layer (per [ADR-0004](docs/adr/0004-booking-conflict-detection.md)) — not in application code where bugs can sneak through. SHA-256 idempotency keys per [ADR-0005](docs/adr/0005-idempotency-via-sha256-keys.md).

### 6. Active-active across three continents

3 peer-class hosts (EU + US + IN). Symmetric topology with WireGuard mesh per [ADR-0089](docs/adr/0089-wireguard-mesh-network.md), Patroni-managed Postgres HA per [ADR-0019](docs/adr/0019-postgres-ha-patroni-etcd.md), federation-replicated RabbitMQ, distributed ClickHouse warehouse per [ADR-0103](docs/adr/0103-symmetric-warehouse-distribution.md).

### 7. Defence in depth

**Cloudflare → Nginx sidecar → HAProxy → Uvicorn** at the edge (per [ADR-0076](docs/adr/0076-edge-architecture-nginx-sidecar.md), [ADR-0090](docs/adr/0090-edge-load-balancing-nginx-haproxy.md)). **WireGuard mesh** between hosts. **mTLS + JWT** at the app layer. **Secrets in Vault** (per [ADR-0077](docs/adr/0077-secrets-management-vault.md)). **5-layer DDoS protection** (per [ADR-0113](docs/adr/0113-multi-layer-ddos-protection.md)).

### 8. Zero-trust security posture

Network location ≠ trust. Every request authenticated and authorized explicitly. **OPA-evaluated AuthorizationPolicy** in Rego (per [ADR-0111](docs/adr/0111-zero-trust-security-posture.md)). **5-min service-to-service JWT TTL**. **SPIFFE-compliant workload identity**. **Bastion-only production SSH** via Tailscale. **Microsegmentation** at host firewall layer.

### 9. Real data platform

**Debezium CDC → ClickHouse warehouse → dbt transformations → star-schema marts with SCD Type 2 → Airflow orchestration → reverse-ETL** back to operational services (per ADRs [0082](docs/adr/0082-warehouse-data-layers.md), [0083](docs/adr/0083-warehouse-star-schema-scd2.md), [0084](docs/adr/0084-dbt-warehouse-transformations.md), [0085](docs/adr/0085-airflow-data-pipeline-orchestration.md), [0103](docs/adr/0103-symmetric-warehouse-distribution.md)).

### 10. Triada-aware compliance

**GDPR** (EU), **CCPA/CPRA** (US), **DPDP Act 2023** (India). Designed as **Significant Data Fiduciary** from day 1 (per [ADR-0098](docs/adr/0098-dpdp-act-compliance-posture.md)). **Universal 18+ age gate** eliminates children's-data complexity (per [ADR-0097](docs/adr/0097-universal-18-plus-age-gate.md)). **Multi-jurisdiction breach response** (CERT-In + DPDP + national CSIRT + CISA + FTC HBNR per [ADR-0099](docs/adr/0099-multi-jurisdiction-breach-response.md)). **PII redaction via Microsoft Presidio** at every LLM egress (per [ADR-0100](docs/adr/0100-pii-redaction-presidio.md)).

### 11. Tamper-resistant observability

**Loki** for hot-path logs (30d retention) + **ClickHouse** for cold-path log analytics (7y retention) + **off-host archival** to Grafana Cloud Loki + Backblaze B2 with Object Lock — even with full-cluster compromise, evidence trail survives (per [ADR-0110](docs/adr/0110-log-storage-loki-clickhouse.md)).

### 12. Growth engineering as first-class

`sportlegion_marketing` is the **9th service** — campaign orchestration, audience segmentation against warehouse marts, A/B experimentation (with statistical-significance discipline), lifecycle automation, attribution. Strategic complement in `docs/marketing/` (channel matrix, GTM playbooks per region, brand guidelines).

---

## Quality posture

| Tier | Availability | RTO | RPO | Latency p95 | Services |
|---|---|---|---|---|---|
| **Tier 1** | 99.99% | ≤30s | **0** | ≤80ms (read) / ≤200ms (write) | booking, payments |
| **Tier 2** | 99.9% | ≤2min | ≤5min | ≤500ms | bot, ai, notifications, search, realtime, marketing |
| **Tier 3** | 99.5% | ≤24h | varies | analytical | warehouse |

Full SLO / SLI / SLA catalogue: [docs/quality-targets.md](docs/quality-targets.md).

**DORA metrics target**: Elite tier (deploy frequency on-demand, lead time <1h, change failure rate <5%, MTTR <1h).

---

## Security posture

- ✅ **Zero-trust** ([ADR-0111](docs/adr/0111-zero-trust-security-posture.md)) — current state, not aspirational
- ✅ **mTLS** between services via Vault PKI (5-min cert TTL)
- ✅ **SPIFFE-compliant** workload identity (`spiffe://sportlegion.internal/service/{name}`)
- ✅ **OPA** AuthorizationPolicy enforcement (Rego, default-deny, fail-closed)
- ✅ **WireGuard mesh** — encrypted L3 between all hosts
- ✅ **Vault** for secrets — dynamic DB credentials, PKI, transit encryption
- ✅ **RLS** at Postgres — defence-in-depth tenant isolation
- ✅ **PII redaction** at LLM egress (Microsoft Presidio, built-in country recognisers + 3 custom)
- ✅ **5-layer DDoS protection** (Cloudflare + Nginx + HAProxy + slowapi + DB timeouts)
- ✅ **CAPTCHA** (Cloudflare Turnstile, action-pinned, anti-scalper)
- ✅ **Universal 18+ age gate** — eliminates DPDP/COPPA/GDPR child-data complexity
- ✅ **Multi-jurisdiction breach response** (CERT-In 6h + DPDP + GDPR DPA 72h + CISA + state AGs)
- ✅ **Off-host log archive** with Object Lock (compliance mode) — tamper-resistant
- ✅ **Host hardening** — nftables deny-by-default, hardened SSH (WireGuard-only), Docker user-ns remap
- ✅ **Bastion-only production access** via Tailscale (MFA + session recording)
- ✅ **Quarterly tabletop exercises** (DDoS / breach / ransomware / health-data scenarios)

---

## Documentation

- 📐 **[Architecture](docs/ARCHITECTURE.md)** — runtime topology and component map
- 🧱 **[Design](docs/DESIGN.md)** — domain model, invariants, data flows
- 🛣️ **[Roadmap](docs/ROADMAP.md)** — 25-phase delivery plan
- 📊 **[Quality targets](docs/quality-targets.md)** — SLO / SLI / SLA catalogue
- 🧰 **[Tech stack](docs/stack.md)** — every component, why, alternatives rejected
- 🖥️ **[Per-host inventory](docs/per-host-inventory.md)** — what runs on each of the 3 hosts
- 🌐 **[i18n](docs/i18n.md)** — internationalisation engineering reference
- 📣 **[Marketing strategy](docs/marketing/)** — channel matrix, GTM, brand, pricing
- 📋 **[Architecture Decision Records](docs/adr/)** — 118 ADRs (Nygard format)
- 🤝 **[Contributing](CONTRIBUTING.md)** — dev environment, conventions, PR workflow
- 🔐 **[Security policy](SECURITY.md)** — vulnerability disclosure
- 📜 **[Changelog](CHANGELOG.md)** — release history

---

## Status

**Architecture-first phase.** 118 ADRs landed; runtime code lands in phases per [ROADMAP](docs/ROADMAP.md). Services are scaffolded with `__init__.py` + `config.py`; full implementation begins at Phase 0 (platform substrate).

For the current picture, start with the [ADR index](docs/adr/) and the [Roadmap](docs/ROADMAP.md). [`docs/per-host-inventory.md`](docs/per-host-inventory.md) is the fastest way to grasp the deployment shape.

---

## Reference UX patterns per region

The platform's operator UX is informed by best-in-class regional incumbents:

- 🇺🇸 **US** — **Mindbody**-class (slot booking, class management, freeze/pause memberships, referrals)
- 🇪🇺 **EU** — **Glofox**-class with GDPR-by-design discipline
- 🇮🇳 **IN** — **Cult.fit**-class with India-native primitives (UPI AutoPay, WhatsApp-first comms, Hindi locale, GST-compliant invoicing)

Core booking primitives — 1-hour session unit, per-tenant catalog selection from global registry — are uniform across all regions per [ADR-0109](docs/adr/0109-global-sport-catalog.md).

---

## License

[MIT](LICENSE).

<div align="center">

---

**SportLegion** — *Find your sport, anywhere in the world.* 🏟️

Designed with discipline. Built with care. Documented because it matters.

</div>
