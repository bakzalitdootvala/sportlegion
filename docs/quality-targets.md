# Quality Targets — SLO / SLI / SLA Catalogue

**Language:** English · [Русский](quality-targets.ru.md)

> The reliability, latency, security, and data-quality targets that SportLegion is designed to meet. These are aspirational baselines derived from public commitments by leading platforms (Apple, Google, Stripe, Cloudflare, AWS) and adapted for SportLegion's sport-health domain. SLOs in this document are **internal targets**; SLAs are **external commitments** (potentially documented in tenant contracts when the platform is commercial). For the runbook responses to violations, see [docs/runbooks/](runbooks/).

## Definitions

- **SLI (Service Level Indicator)** — a measurable metric (e.g. "99.5% of requests complete in < 200 ms")
- **SLO (Service Level Objective)** — an internal target for an SLI ("we commit to at least 99.95% availability")
- **SLA (Service Level Agreement)** — an external commitment, typically with consequences (refunds, credits) on violation
- **Error budget** — `(1 - SLO)` over a window; the budget of permitted failures before SLO is at risk
- **Burn rate** — current rate of error budget consumption; if higher than 1×, on track to violate SLO before window ends

This document tracks **SLOs** primarily — internal commitments that drive engineering priorities. SLAs are subsets that become formal customer commitments at commercialisation.

---

## 1. Availability targets

Per-service availability over rolling 30-day windows. Tiered by service criticality.

### Tier 1 — User-facing transactional surfaces

These directly affect the customer experience. Target matches AWS S3 / Stripe API public commitments.

| Service | SLO | Equivalent downtime / 30 days | Equivalent / year |
|---|---|---|---|
| `sportlegion_booking` API | **99.99%** | 4 m 19 s | 52 m 36 s |
| `sportlegion_payments` API + webhook ingestion | **99.99%** | 4 m 19 s | 52 m 36 s |
| `sportlegion_realtime` connection acceptance | **99.95%** | 21 m 36 s | 4 h 22 m |
| `sportlegion_bot` Telegram webhook ingest | **99.95%** | 21 m 36 s | 4 h 22 m |

### Tier 2 — User-facing read-only surfaces

Latency-sensitive reads; some degradation acceptable under load.

| Service | SLO | Equivalent / 30 days |
|---|---|---|
| `sportlegion_search` query API | **99.95%** | 21 m 36 s |
| `sportlegion_ai` RAG query API | **99.9%** | 43 m 12 s |
| Catalog read endpoints (`/v1/services`, `/v1/locations`, `/v1/sports`) | **99.99%** | 4 m 19 s |

### Tier 3 — Internal / batch surfaces

Non-customer-facing; hour-long outages are recoverable.

| Service | SLO | Equivalent / 30 days |
|---|---|---|
| `sportlegion_warehouse` (Airflow / dbt jobs successful run) | **99.5%** | 3 h 36 m |
| `sportlegion_notifications` template-send (per-channel) | **99.9%** | 43 m 12 s |
| Admin surfaces (`/v1/admin/*`) | **99.5%** | 3 h 36 m |

### Composite SLO

End-to-end booking flow (user requests → confirmed booking) requires several services in the critical path: bot → booking → payments → notifications. Composite availability:

- **End-to-end booking confirmation success rate: 99.9%** (allowing for transient failures and retries)
- **No data loss in the path: 100%** (RPO = 0 for all persistent state per [ADR-0088](adr/0088-synchronous-replication-postgres.md))

---

## 2. Recovery targets

### RTO — Recovery Time Objective

How long the system can be unavailable in the worst case.

| Failure mode | RTO target | Mechanism |
|---|---|---|
| **Postgres primary host failure** | **≤ 30 s** | Patroni-managed automatic failover per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md) |
| **Single application service crash on one host** | **≤ 10 s** | systemd auto-restart + Cloudflare LB health check removal |
| **Single application service crash across all hosts** | **≤ 60 s** | Cross-host failover; investigate via runbook |
| **RabbitMQ node failure** | **≤ 30 s** | Quorum queues per [ADR-0079](adr/0079-rabbitmq-topology.md) — automatic failover |
| **Vault node failure** | **≤ 60 s** | Raft re-election; existing cached tokens valid through outage |
| **Cloudflare Origin Certificate expiry** | **≤ 30 m** | Vault-templated cert rotation; alert at 30 days remaining |
| **Whole-region outage (1 of 3 hosts)** | **≤ 60 s** | Active-active: traffic routes to remaining 2 hosts |
| **Whole-region outage (2 of 3 hosts simultaneously)** | **≤ 4 h** | Manual recovery; restore from backup or failover host |
| **Catastrophic data loss requiring backup restore** | **≤ 4 h** | Documented restore drill from latest backup (RPO = backup interval) |
| **Cold-start from off-site backups** | **≤ 24 h** | Worst case: rebuild infrastructure from off-site backups + Terraform |

These targets align with public Stripe HA documentation (~30 s automatic failover) and exceed AWS RDS Multi-AZ defaults.

### RPO — Recovery Point Objective

How much data loss is acceptable.

| Data class | RPO target | Mechanism |
|---|---|---|
| **All Postgres data** (booking, payments, notifications, search, warehouse_metadata, realtime) | **0 (zero)** | Synchronous replication per [ADR-0088](adr/0088-synchronous-replication-postgres.md); committed writes durable on at least 3 copies |
| **RabbitMQ persistent messages** | **≤ 5 s** | Quorum queues with publisher confirms per [ADR-0079](adr/0079-rabbitmq-topology.md) |
| **MinIO object storage** | **≤ 60 s** | Site replication across hosts |
| **Vault secrets** | **0 (zero)** | Raft consensus; majority of nodes durably stored before commit |
| **ClickHouse warehouse data** | **≤ 5 m** | CDC source of truth in Postgres (RPO=0); warehouse is derived; loss recoverable by replay |

**Rationale for RPO=0 on Postgres:** the sport-health domain — wearable activity data, contraindications, medical_attention_tier, audit logs of safety-critical decisions — cannot tolerate any data loss without compromising user safety or compliance posture. See [ADR-0088](adr/0088-synchronous-replication-postgres.md) for the policy detail.

### Backup retention and restore drills

| Backup tier | Retention | Restore drill cadence |
|---|---|---|
| **Hot** (last 7 days) | 7 days | Monthly automated drill in staging environment |
| **Warm** (8-30 days) | 30 days | Quarterly drill |
| **Cold** (31-365 days) | 1 year | Annual drill |
| **Off-site** (defence against single-cloud incidents) | 1 year | Annual drill |

Restore drills are mandatory operational milestones — a "we have backups" claim without periodic restore drills is unverified. Failed drills trigger immediate runbook investigation.

---

## 3. Latency targets

Latency-sensitive endpoints have explicit p50 / p95 / p99 / p99.9 targets. These align with conventions popularised by Google's "The Tail at Scale" and adopted by Stripe / Shopify-class platforms.

### Booking core (`sportlegion_booking`)

| Endpoint class | p50 | p95 | p99 | p99.9 | Notes |
|---|---|---|---|---|---|
| Catalog reads (`/v1/services`, `/v1/locations`, `/v1/sports`) | 30 ms | 100 ms | 200 ms | 500 ms | Cacheable; CDN-edge cached for anonymous reads |
| Availability lookup (`/v1/availability/slots`) | 50 ms | 150 ms | 300 ms | 1 s | p99 target per [DESIGN.md](DESIGN.md) `< 200 ms at 100 RPS` validated |
| Booking create / confirm | 100 ms | 300 ms | 500 ms | 1.5 s | Includes synchronous payment-intent creation |
| Auth (`/v1/auth/login`) | 100 ms | 200 ms | 400 ms | 1 s | argon2id verification dominates p50 |
| Self-service (`/v1/me/*`) | 50 ms | 150 ms | 300 ms | 800 ms | |

### Payments (`sportlegion_payments`)

| Endpoint class | p50 | p95 | p99 | p99.9 |
|---|---|---|---|---|
| Payment intent creation (booking → payments) | 200 ms | 500 ms | 1 s | 2 s |
| Webhook ingestion `/v1/hooks/{provider}` | 30 ms | 100 ms | 250 ms | 500 ms |

(Provider-side latency is excluded; SLO is on our processing only.)

### AI service (`sportlegion_ai`)

LLM operations have inherently high latency. Targets are realistic for the underlying models.

| Operation | p50 | p95 | p99 | Notes |
|---|---|---|---|---|
| RAG query end-to-end (intent → retrieval → synthesis → safety) | 1.5 s | 4 s | 8 s | Streaming: first-token-latency is also tracked separately |
| First-token-latency (streaming responses) | 400 ms | 800 ms | 1.5 s | Critical for perceived responsiveness |
| Tool call (read-only catalog tools per [ADR-0026](adr/0026-tool-calling-scope-and-injection-defense.md)) | 50 ms | 150 ms | 300 ms | Just an HTTP call to booking |
| Embedding generation per chunk | 30 ms | 100 ms | 250 ms | OpenAI `text-embedding-3-large` |
| Cohere reranker call | 100 ms | 300 ms | 500 ms | Per [ADR-0043](adr/0043-reranker-cohere-with-bge-fallback.md) |

### Search service (`sportlegion_search`)

| Endpoint class | p50 | p95 | p99 | Notes |
|---|---|---|---|---|
| Catalog search (`/v1/catalogue/services?q=...`) | 30 ms | 80 ms | 150 ms | Sub-100ms p95 target per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) |
| Admin global search | 50 ms | 150 ms | 300 ms | Cross-entity UNION queries |

### Realtime service (`sportlegion_realtime`)

| Operation | p50 | p95 | p99 |
|---|---|---|---|
| WebSocket / SSE connection upgrade (with JWT validation) | 30 ms | 100 ms | 200 ms |
| Event-to-client fan-out latency | 10 ms | 50 ms | 100 ms |

### Notifications (`sportlegion_notifications`)

| Operation | p50 | p95 | p99 |
|---|---|---|---|
| Event consumed → notification dispatched (in-process) | 100 ms | 500 ms | 1 s |
| End-to-end (event → user receives via channel) | 5 s | 30 s | 60 s |

(End-to-end depends on third-party channels; the SLO is delivery success, not third-party latency.)

### Inter-service S2S RPC latency

| Path | p95 |
|---|---|
| Same-host service-to-service over loopback (rare) | < 5 ms |
| Cross-host service-to-service via nginx + mTLS | < 50 ms |
| Cross-region service-to-service | depends on geographic distance; ~100-200 ms |

---

## 4. Throughput targets

MVP-scale baselines. Phase 20 load-tests validate these.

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

Each Tier-1 service has a 30-day error budget calculated as `(1 - SLO) × 30 days`.

For 99.99% SLO: error budget = 4 m 19 s of downtime per 30 days.

### Burn rate alerts

Per [Google SRE Workbook recommendations](https://sre.google/workbook/alerting-on-slos/):

The Workbook's multi-window multi-burn-rate pattern uses **three** tiers, each pairing a long window (what triggers) with a short window (what confirms the burn is still happening, so the alert resolves instead of hanging on after recovery). Both windows must be over the burn-rate threshold for the alert to fire.

| Burn rate | Long window | Short window | Budget consumed when it fires | Severity | Implication |
|---|---|---|---|---|---|
| **14.4×** | 1 hour | 5 min | **2%** | **P1** (immediate page) | Will exhaust the 30-day budget in ~2 days |
| **6×** | 6 hours | 30 min | **5%** | **P2** (page during business hours) | Will exhaust the budget in ~5 days |
| **1×** | 3 days | 6 hours | **10%** | **P3** (ticket, review at next stand-up) | Exactly on track to exhaust the budget at window end |

The "budget consumed" column is the arithmetic that justifies each tier — burn rate × (long window ÷ 30 days). It is not decorative: those percentages are what an operator is being woken up *for*, and a tier whose stated percentage does not match its own multiplication is an alert threshold that fires at the wrong time.

A sustained rate **below 1×** needs no alert at all — it is the definition of healthy, and it shows up on the dashboard rather than in anyone's pager.

### Error budget exhausted

When the 30-day error budget is **exhausted**:

1. **Feature releases halted** for the affected service. Only reliability fixes are deployed.
2. **Incident review** with the entire team: what consumed the budget, was it expected, what's the recovery plan.
3. **SLO review** at end of 30-day window: should the SLO target change? was the budget too tight?

This is the core tension in SRE — budget exhaustion forces engineering to invest in reliability over features. The policy is non-negotiable.

---

## 6. Security SLOs

Drawn from public commitments by mature security-conscious platforms (Cloudflare, GitHub, AWS).

| Metric | Target | Mechanism |
|---|---|---|
| **Critical CVE remediation time** | ≤ 24 h | Dependency scanning per [ADR-0037](adr/0037-dependency-security-and-sbom.md); auto-PR via Renovate |
| **High CVE remediation time** | ≤ 7 days | Same |
| **Medium CVE remediation time** | ≤ 30 days | Same |
| **Internal CA cert rotation** | every 5 years | Per [ADR-0080](adr/0080-service-to-service-auth.md) |
| **Service mTLS cert rotation** | every 90 days | Vault PKI auto-rotation; Vault Agent renews at 60-day mark |
| **JWT signing key rotation** | every 90 days | Per [ADR-0014](adr/0014-auth-jwt-rotation.md), [ADR-0080](adr/0080-service-to-service-auth.md) |
| **Postgres password rotation** | every 1 hour (dynamic creds) | Vault Database secret engine per [ADR-0077](adr/0077-secrets-management-vault.md) |
| **API key rotation (OpenAI, Stripe, etc.)** | every 90 days, manual | To be documented in `docs/runbooks/secret-rotation.md` |
| **Vault root token usage** | ≤ 1 per quarter, with two-person-rule | Per [ADR-0038](adr/0038-secrets-rotation-policy.md) |
| **Audit log lossiness** | 0 events lost | Append-only, replicated, archived per [ADR-0011](adr/0011-interaction-log-vs-audit-log.md) |
| **Secrets accidentally committed to git** | 0 | gitleaks scanning in CI; pre-commit hook |
| **Time from incident detection to user notification** | ≤ 24 h for breaches | GDPR Article 34 alignment (Art. 33 is the supervisory-authority clock; Art. 34 is the data-subject one); runbook |
| **Time from breach detection to regulator notification** | ≤ 72 h | GDPR Article 33; to be documented in `docs/runbooks/data-breach-response.md` |

---

## 7. Data quality SLOs

For the warehouse pipeline ([ADR-0082](adr/0082-warehouse-data-layers.md), [ADR-0083](adr/0083-warehouse-star-schema-scd2.md), [ADR-0084](adr/0084-dbt-warehouse-transformations.md), [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md)).

### Freshness

| Layer | Target freshness | Alert threshold |
|---|---|---|
| `raw_*` tables (CDC) | ≤ 30 s behind Postgres primary | Warning at 1 m, Critical at 5 m |
| `stg_*` models (refreshed hourly) | ≤ 65 m | Warning at 90 m |
| `marts/dim_*` (refreshed daily) | ≤ 25 h | Warning at 26 h |
| `marts/fact_*` (refreshed hourly) | ≤ 65 m | Warning at 90 m |
| `marts/agg_*` (varies by mart) | per-mart documented | per-mart |
| Snapshot dbt-snapshots (SCD-2) | ≤ 16 m for fast snapshots, ≤ 65 m for slow | Warning at 2× target |

### Reconciliation

Per [ADR-0083](adr/0083-warehouse-star-schema-scd2.md):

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

A failed test **blocks the dbt build** — the policy is "no broken data in marts".

---

## 8. DORA metrics

DevOps Research and Assessment (DORA) metrics per Google's State of DevOps Report. SportLegion targets **Elite** tier.

| Metric | Elite tier (DORA) | SportLegion target |
|---|---|---|
| **Deployment frequency** | On-demand (multiple times per day) | Daily releases per service when active development; weekly on stable services |
| **Lead time for changes** | < 1 hour (commit → production) | < 2 hours |
| **Change failure rate** | < 5% | < 5% |
| **Time to restore service** | < 1 hour | < 30 min for transactional services (matches RTO) |

---

## 9. Customer success metrics (when commercial)

These become relevant at commercialisation; recorded here as forward-looking targets.

| Metric | Target |
|---|---|
| Notification delivery success rate (across channels) | 99.5% |
| Payment authorisation success rate | 95% (provider-determined floor) |
| Booking conversion rate (search → booking → confirmed) | tracked, not gated |
| AI grounding success rate (queries with cited source) | 95% |
| AI safety verdict — false-positive blocking rate | < 5% (legitimate queries blocked by Safety Reviewer) |
| AI safety verdict — false-negative rate (miss rate) | < 0.1% (unsafe content escapes Safety Reviewer) |

---

## 10. Cost SLOs

Sustainability commitments (reference-deployment scope; commercial deployment would adjust).

| Cost metric | Target |
|---|---|
| Total monthly infrastructure spend (3 hosts + bandwidth + storage) | ≤ $200 |
| Total monthly third-party API spend (OpenAI, Cohere, etc.) at reference-deployment traffic | ≤ $100 |
| Total monthly all-in operational cost | ≤ $300 |
| Cost per AI query (LLM tokens + reranker + embedding) | ≤ $0.05 |

Cost overruns of > 50% trigger investigation per [ADR-0033](adr/0033-cost-model-methodology.md).

---

## 11. How these targets are monitored

Every SLO above maps to a Prometheus alert rule + Grafana dashboard:

- **Availability SLOs** → uptime checks via blackbox exporter + per-service `/health/live` and `/health/ready` rates of 5xx vs 2xx
- **Latency SLOs** → p50/p95/p99 calculated from `http_request_duration_seconds` histogram per route; OpenTelemetry traces for distributed-latency
- **Recovery RTO** → chaos drills (kill a pod, time to recovery); recorded in Grafana annotation
- **RPO** → reconciliation jobs comparing primary vs replica vs warehouse row counts
- **Burn rate** → multi-window multi-burn-rate alerts via Prometheus alerting per Google SRE Workbook
- **Security SLOs** → CVE-scanning CI status; secret-rotation timestamps tracked in Vault audit log
- **Data quality SLOs** → dbt test results streamed to Loki; reconciliation drift recorded in Prometheus

Dashboards are planned as versioned JSON under `ops/grafana/dashboards/slo/`; the directory arrives with Phase 0 ([ROADMAP](ROADMAP.md)), alongside the stack that emits these metrics.

---

## 12. Reviewing and revising targets

This document is **reviewed quarterly**:

- **Reduce** targets that are consistently exceeded by a wide margin (gives back error budget for risk-taking)
- **Tighten** targets that are consistently met with no margin (raises the bar)
- **Adjust** targets that are consistently violated (acknowledge reality + plan investment to reach the target)

Targets that are violated for two consecutive quarters trigger an architectural review — either the target is unrealistic for the current architecture, or the architecture needs investment.

---

## Further reading

- [DESIGN.md](DESIGN.md) — domain model, invariants, data flows
- [ARCHITECTURE.md](ARCHITECTURE.md) — runtime topology
- [ADR-0032 — SLO and error-budget policy](adr/0032-slo-and-error-budget-policy.md)
- [ADR-0086 — Capacity planning baseline](adr/0086-capacity-planning-baseline.md)
- [ADR-0087 — Multi-region data residency](adr/0087-multi-region-data-residency.md)
- [ADR-0088 — Synchronous replication policy](adr/0088-synchronous-replication-postgres.md)
- Google SRE Book and Workbook ([sre.google](https://sre.google))
- DORA State of DevOps annual reports
