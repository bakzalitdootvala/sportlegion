# 0110. Log storage and search architecture — Loki primary + ClickHouse long-term + tamper-resistant off-host archive

- **Status:** Proposed
- **Date:** 2026-05-18
- **Deciders:** @bakzalitdootvala
- **Revision history:**
  - 2026-05-18 — Proposed (closes the gap left by [ADR-0018](0018-opentelemetry-collector.md) which selected OpenTelemetry Collector as the telemetry backbone but did not nail down the log-storage backend explicitly).
  - 2026-05-24 — Amended (adds **off-host append-only log archive** layer — Loki + ClickHouse both live on the same 3 hosts, so a fully-compromised cluster could destroy local logs; **vector.dev shipper streams logs in real-time to an external immutable sink** (Grafana Cloud Loki free-tier primary + Backblaze B2 with object-lock as second-source) so attacker with root on all 3 hosts cannot delete the evidence trail; security-class events are double-shipped before local persistence to minimise the loss window).

## Context

[ADR-0018](0018-opentelemetry-collector.md) established **OpenTelemetry Collector** as the single telemetry backbone — every service emits logs/metrics/traces through OTel and OTel exports to backends. The metrics backend is **Prometheus**, the traces backend is **Jaeger**, but the **log backend was left unstated** in the ADR (only the stack mention "OpenTelemetry, Prometheus, Loki, Jaeger, Grafana" appears in [ADR-0071](0071-service-decomposition-nine-services.md)).

This ADR closes that gap.

The platform runs **9 services × 3 hosts** with substantial expected log volume:

- Application logs from each service (FastAPI request logs, business-event logs, error logs, AI-pipeline stage logs)
- Infrastructure logs (Patroni state changes, Vault audit, RabbitMQ, Nginx, HAProxy, Postgres slow-query log, ClickHouse query log)
- Security-relevant logs (auth attempts, RLS policy denials, rate-limit triggers, breach-response trigger conditions)
- Marketing-campaign logs (per [ADR-0107](0107-marketing-service-bounded-context.md))

Realistic estimate: **5-50 GB of structured logs per day** across the platform at moderate scale, growing with traffic. Two distinct usage patterns:

1. **Hot path** (last 7-30 days): incident response, debugging, real-time tail — needs **fast queries with structured filters** (by service, tenant, request_id, level)
2. **Cold path** (30 days - 7 years): security audit, behavioural analysis, compliance retention (per [ADR-0099](0099-multi-jurisdiction-breach-response.md) requires 7-year evidence retention) — needs **cheap storage + SQL-grade analytics**

A single backend cannot optimise for both. Hot-path-optimised systems (ElasticSearch) cost too much at retention scale. Cold-path-optimised systems (object storage with Athena-style query) are too slow for incident response.

## Decision

**Hybrid architecture: Loki for hot-path operational logs (real-time, 30-day retention) + ClickHouse for cold-path long-term log analytics (7-year retention). OpenTelemetry Collector pipes logs to both. Grafana is the unified UI for hot-path; ClickHouse SQL via Metabase or direct query for cold-path.**

### Architecture diagram

```
[Service]
  │ structured JSON logs (Python `structlog`)
  ▼
[OTel Collector]  per-host
  │
  ├──► [Loki]  per-tenant labels, 30-day retention
  │     │  storage: MinIO (object storage)
  │     │  index: Loki internal (BoltDB-shipper to MinIO)
  │     │
  │     └──► [Grafana]  LogQL queries, alert rules
  │
  └──► [ClickHouse]  table: warehouse.fct_application_logs
         │  daily Airflow DAG batches Loki → ClickHouse
         │  retention: 7 years — **self-imposed**, not a regulatory floor (see note below)
         │
         └──► [Metabase / direct SQL]  analytical queries
```

### Why Loki for hot path

- **Cheap storage**: indexes only label metadata (`{service, tenant, level, env}`), not log content. Content is gzip-compressed in MinIO. ~10× cheaper storage vs ElasticSearch full-text indexing.
- **LogQL** is PromQL-shaped — engineers familiar with Prometheus learn it in minutes
- **Native Grafana integration**: one click from a metric spike to the underlying logs
- **Multi-tenancy first-class**: Loki has built-in `X-Scope-OrgID` for tenant isolation; we use platform `tenant_id` as the org-id when querying tenant-specific logs (admin context)
- **Retention by stream-label**: 30-day default, tunable per service if needed
- **Already in the assumed stack** (mentioned in ADR-0071) — formalisation, not re-architecture

### Why ClickHouse for cold path

- **Already deployed** as the warehouse per [ADR-0103](0103-symmetric-warehouse-distribution.md) — no new infrastructure
- **Columnar compression** is 10-20× — 7-year retention becomes economically feasible
- **SQL queries** for compliance-driven analytics ("show me all failed login attempts for IN tenants in Q3 2026" — single SQL query)
- **Joinable with operational marts** — log analytics correlate with business metrics (e.g. error rate by tenant tier, anomaly detection on AI-call failures)
- **Long-term aggregations**: rollups (hourly / daily) reduce query cost on years of data

### Log structure (structured logging contract)

Every log line is JSON with these mandatory fields:

```json
{
  "timestamp": "2026-05-18T12:34:56.789Z",  // UTC ISO 8601 per ADR-0104
  "service": "sportlegion_booking",          // service name
  "version": "0.1.4",                        // service version
  "environment": "production",               // env
  "host": "host-eu-1",                       // physical host
  "tenant_id": "tnt_01HXY...",              // tenant context (or null for system)
  "request_id": "req_01HXY...",             // correlation id (per ADR-0018 OTel trace_id)
  "user_id": "usr_01HXY...",                // null for unauthenticated
  "level": "INFO",                          // DEBUG | INFO | WARN | ERROR | CRITICAL
  "event": "booking.created",               // structured event name
  "message": "Booking created for user X",  // human-readable
  "duration_ms": 47,                        // for timed operations
  "...": "..."                              // event-specific structured fields
}
```

Mandatory fields enforced by `structlog` formatter — code review block on PRs missing them. Sensitive fields (PII) sanitised per [ADR-0012](0012-log-payload-sanitisation.md).

### Loki labels (hot-path indexed dimensions)

Labels (cardinality bounded — never put `request_id` or `user_id` as labels — they explode index):

- `service` (9 values)
- `environment` (3 values: dev/staging/production)
- `host` (3 values: host-eu-1, host-us-1, host-in-1)
- `tenant_id` (bounded by tenant count; ~thousands at scale — acceptable for Loki)
- `level` (5 values)

Everything else stays in the log content (LogQL `|= "request_id"` for filtering).

### ClickHouse schema for cold path

```sql
CREATE TABLE warehouse.fct_application_logs (
    timestamp DateTime64(9, 'UTC'),
    service LowCardinality(String),
    environment LowCardinality(String),
    host LowCardinality(String),
    tenant_id String,
    request_id String,
    user_id String,
    level Enum('DEBUG'=1, 'INFO'=2, 'WARN'=3, 'ERROR'=4, 'CRITICAL'=5),
    event LowCardinality(String),
    message String,
    duration_ms Nullable(UInt32),
    extra String CODEC(ZSTD(3))   -- JSON dump of remaining fields
)
ENGINE = ReplicatedMergeTree('/clickhouse/tables/{shard}/fct_application_logs', '{replica}')
PARTITION BY toYYYYMM(timestamp)
ORDER BY (service, tenant_id, timestamp)
TTL timestamp + INTERVAL 7 YEAR DELETE;
```

`PARTITION BY toYYYYMM` enables fast partition-drop on TTL expiry.
`ORDER BY (service, tenant_id, timestamp)` matches dominant query patterns.
`LowCardinality` types compress aggressively for repeated values.
`ZSTD(3)` codec on free-form extra field.

### Daily Loki → ClickHouse loader

Airflow DAG `loki_to_clickhouse_daily` (per [ADR-0085](0085-airflow-data-pipeline-orchestration.md)):

- Runs at 02:00 UTC daily
- Pulls previous day's logs from Loki via `/loki/api/v1/query_range`
- Transforms to ClickHouse row format
- Bulk INSERT to `warehouse.fct_application_logs`
- Verifies count match Loki vs ClickHouse → alert on drift
- After 30 days, Loki TTL evicts; ClickHouse keeps for 7 years

### Retention by purpose

| Log class | Loki retention | ClickHouse retention |
|---|---|---|
| Application (INFO+) | 30 days | 7 years |
| Application (DEBUG) | 7 days | not loaded |
| Infrastructure (Patroni, Vault, RabbitMQ) | 30 days | 1 year |
| Security audit (auth, RLS denials) | 90 days | **7 years** (self-imposed; see retention note) |
| Marketing campaign delivery | 30 days | 2 years |
| AI inference audit (per [ADR-0100](0100-pii-redaction-presidio.md)) | 30 days | **7 years** (algorithmic accountability) |

**Where the retention numbers actually come from.** The seven-year figure is **our policy, not a statutory floor**, and it is worth being precise because the opposite claim would be both wrong and legally awkward:

- **CERT-In** (Directions of 28 April 2022 under §70B(6), IT Act 2000) requires ICT-system logs to be enabled and maintained securely for a **rolling 180 days**, and states they shall be maintained within Indian jurisdiction. **CERT-In's own FAQ of 18 May 2022 (Q35) softens that materially**: logs may be stored outside India provided they can be produced to CERT-In within a reasonable time. The hard in-India requirement is reserved by Q36 for **records of financial transactions**. We treat the strict reading as the design floor — the Indian host keeps a local copy — but the honest statement is that the binding constraint is *producibility on demand*, plus genuine residency for financial-transaction records.
- **DPDP** imposes **no** log-retention minimum at all. It pushes the other way — §8(7) requires erasure once the purpose is served or consent is withdrawn.
- **GDPR Art. 5(1)(e)** (storage limitation) makes long retention something we must *justify*, not something we may assume. Holding personal data for seven years on the strength of a mandate that does not exist is exactly the answer a supervisory authority would not accept.

So: 180 days is the floor we must clear for CERT-In; seven years is a deliberate choice for security-incident forensics on **pseudonymised, security-class** events only, and it is reviewed against storage-limitation pressure rather than presented as compliance.

### Per-tenant log access

For tenant-operator dashboards (showing their own tenant's activity):

- Loki query enforces `{tenant_id="tnt_..."}` label match (server-side enforced via OPA policy per [ADR-0111](0111-zero-trust-security-posture.md))
- ClickHouse query for analytics enforces `WHERE tenant_id = '...'` via parameterised query + RLS-equivalent middleware
- Cross-tenant query requires `platform_admin` role (DPO + ops staff only)

### Search experience

**Hot path (Grafana → Loki)**:

- "Show me all errors in booking service for tenant X in last hour"
- LogQL: `{service="sportlegion_booking", tenant_id="tnt_X", level="ERROR"} |= "BookingError"`
- Sub-second response

**Cold path (Metabase/SQL → ClickHouse)**:

- "All RLS-denial events grouped by tenant for last quarter"
- SQL: `SELECT tenant_id, count() FROM warehouse.fct_application_logs WHERE event = 'rls.denied' AND timestamp >= '2026-01-01' AND timestamp < '2026-04-01' GROUP BY tenant_id ORDER BY count() DESC`
- Few-second response on year-scale data

### Alerting on logs

Grafana alerts on Loki queries:

- Error-rate threshold per service (e.g. `count_over_time({service="sportlegion_booking", level="ERROR"}[5m]) > 10` → alert)
- Specific event patterns (RLS denial spike, auth failure spike, payment failure spike)
- Latency p95 threshold per endpoint
- Per-tenant anomaly thresholds

Alerts route to PagerDuty (production) / Slack (staging).

### Observability of the observability stack

Loki itself emits Prometheus metrics; OTel Collector emits self-metrics; ClickHouse has system tables. Meta-monitoring is part of [ADR-0018](0018-opentelemetry-collector.md) Grafana dashboards.

### Capacity

Per-host Loki node:
- ~100 GB local cache, rest in MinIO
- ~2 GB RAM
- ~1 CPU core

Per-host ClickHouse already sized per [ADR-0103](0103-symmetric-warehouse-distribution.md); log table adds ~10-30% to existing ClickHouse storage (10-20× compression on log content).

Total cost increment: **~$10-20/month per host** in MinIO storage + zero new infrastructure.

### Failure modes

- **Loki down**: OTel Collector buffers locally (configurable persistent queue), retries. Logs delayed but not lost. ClickHouse path still works (Airflow DAG retries).
- **ClickHouse down**: long-term loader fails, alerts, retries next day. Loki path unaffected.
- **MinIO down**: Loki uses local cache temporarily, then degrades. Cross-region MinIO replication mitigates.
- **OTel Collector down**: per-service `structlog` writes to local file as fallback; vector.dev / Promtail scoops on recovery.
- **Full-cluster compromise** (root on all 3 hosts): local Loki + ClickHouse + MinIO can all be wiped by attacker; **off-host archive (see below) survives**.

---

## Off-host append-only log archive

### The threat the local-only architecture does not address

Loki, ClickHouse, MinIO, and Postgres logs all live on the same 3 hosts. An attacker who achieves root on all 3 (worst-case scenario) can:

1. Wipe local Loki (delete MinIO buckets that store its chunks)
2. Drop ClickHouse log table (`DROP TABLE warehouse.fct_application_logs`)
3. Disable structured-log emission so new evidence never lands
4. Erase the audit trail entirely — investigators cannot reconstruct what happened

This violates the **assume-breach** principle of [ADR-0111](0111-zero-trust-security-posture.md) at the observability layer. Logs must continue to exist in a place the local attacker cannot reach.

### Decision

**Every host runs a `vector.dev` log shipper as a sidecar (alongside but separate from OpenTelemetry Collector). Vector tails journald + container logs and ships in parallel to:**

1. **Local Loki** (operational, fast queries) — existing primary
2. **Grafana Cloud Loki Free Tier** — external immutable copy, primary off-host
3. **Backblaze B2 with object-lock** — external immutable copy, second-source archival

**Security-class events** (auth attempts, RLS denials, OPA decisions, breach-response triggers, admin actions, Vault audit) are emitted **directly to off-host sinks first** (then locally) — not buffered locally before shipping — minimising the loss window if compromise is in progress.

### Why vector.dev (and not Promtail or Fluent Bit)

- **Multi-sink in parallel** (single tail → fan-out to N sinks) — Promtail is Loki-only
- **Strong reliability semantics** — disk-buffered, exactly-once-where-supported, resumable on restart
- **VRL (Vector Remap Language)** — transforms / routing in config, not code
- **Rust** — fast, low memory footprint
- **Active development**, single binary, no JVM (Logstash is heavier)

### Why Grafana Cloud Loki Free Tier as primary off-host

- **Free**: 50 GB/month logs ingested, 14-day retention — more than our expected baseline
- **Same query language** (LogQL) as local Loki — operators don't context-switch
- **Hosted by Grafana Labs**: not on our hosts, attacker's root does not reach it
- **Tenant-isolated** in Grafana Cloud — separate org from our hosting
- **Upgrade path**: Pro tier $8/mo per 100GB if free tier exceeded

### Why Backblaze B2 (with object-lock) as second-source

- **Object Lock in compliance mode** — files cannot be deleted or modified for the configured retention period (set to 30 days minimum, 7 years for audit-class)
- **Cheap**: ~$0.005/GB/month; ~$5/month for our scale
- **Independent from Grafana Cloud** — defence in depth (one provider compromised doesn't kill both)
- **S3-compatible API** — vector.dev S3 sink works directly
- Comparable: AWS S3 with Object Lock ($0.023/GB/mo, more expensive); Wasabi ($0.0059/GB/mo, similar to B2)

### Vector.dev configuration architecture

`/etc/vector/vector.toml` per host (rendered by Ansible per [ADR-0112](0112-host-hardening-firewall-docker.md)):

```toml
# Sources
[sources.journald]
type = "journald"
exclude_units = ["dbus.service"]

[sources.docker]
type = "docker_logs"
include_labels = ["sportlegion.*"]

# Transforms — parse JSON, enrich, route
[transforms.parse]
type = "remap"
inputs = ["journald", "docker"]
source = '''
  parsed, err = parse_json(.message)
  if err == null { . = merge(., parsed) }
  .host = get_env_var!("SPORTLEGION_HOST_ID")
  .source = "vector"
'''

# Classify security-class events for direct-to-remote routing
[transforms.classify_security]
type = "filter"
inputs = ["parse"]
condition = '.event in [
  "auth.failed", "auth.success", "rls.denied",
  "opa.decision", "vault.audit",
  "admin.action", "breach.detected",
  "ratelimit.severe", "ddos.suspected"
]'

# Sinks
[sinks.loki_local]
type = "loki"
inputs = ["parse"]
endpoint = "http://10.0.0.{{host_id}}:3100"
compression = "snappy"
labels = { service = "{{ service }}", host = "{{ host }}", level = "{{ level }}" }

[sinks.loki_grafana_cloud]
type = "loki"
inputs = ["parse"]
endpoint = "https://logs-prod-XXX.grafana.net"
auth.strategy = "basic"
auth.user = "${GRAFANA_CLOUD_USER}"
auth.password = "${GRAFANA_CLOUD_API_KEY}"
labels = { service = "{{ service }}", host = "{{ host }}", level = "{{ level }}" }
buffer.type = "disk"
buffer.max_size = 1073741824     # 1 GB local buffer; resumes on Grafana Cloud recovery

[sinks.b2_archive]
type = "aws_s3"
inputs = ["parse"]
bucket = "sportlegion-logs-archive"
endpoint = "https://s3.us-west-002.backblazeb2.com"
region = "us-west-002"
auth.access_key_id = "${B2_ACCESS_KEY_ID}"
auth.secret_access_key = "${B2_SECRET_ACCESS_KEY}"
compression = "gzip"
key_prefix = "{{host_id}}/%Y/%m/%d/"
batch.timeout_secs = 60
batch.max_bytes = 10485760
buffer.type = "disk"
buffer.max_size = 5368709120     # 5 GB local buffer

# Security-class events go direct-to-remote (priority routing)
[sinks.security_grafana_cloud_priority]
type = "loki"
inputs = ["classify_security"]
endpoint = "https://logs-prod-XXX.grafana.net"
auth.strategy = "basic"
auth.user = "${GRAFANA_CLOUD_USER}"
auth.password = "${GRAFANA_CLOUD_API_KEY}"
labels = { service = "{{ service }}", level = "{{ level }}", security = "true" }
buffer.type = "memory"           # short buffer; ship immediately
buffer.max_events = 1000
batch.timeout_secs = 1           # 1-second batching for security events

[sinks.security_b2_priority]
type = "aws_s3"
inputs = ["classify_security"]
bucket = "sportlegion-security-events"     # separate bucket with longer object-lock
endpoint = "https://s3.us-west-002.backblazeb2.com"
key_prefix = "security/{{host_id}}/%Y/%m/%d/"
batch.timeout_secs = 5
buffer.type = "disk"
buffer.max_size = 524288000      # 500 MB
```

### Object Lock policy on B2 buckets

Two buckets, different retention:

- `sportlegion-logs-archive` — 30-day Object Lock (compliance mode); operational logs
- `sportlegion-security-events` — **7-year Object Lock** (compliance mode); security/audit-class events for breach-investigation evidence per [ADR-0099](0099-multi-jurisdiction-breach-response.md). The seven years are **self-imposed**, not mandated — see the retention note below

**Compliance mode** means even the B2 root account cannot delete files before retention expires. The platform itself cannot rewrite history. This is the strongest tamper-resistance available.

### Cryptographic chain-of-custody (optional hardening)

For audit-grade tamper-evidence, the security-class log shipper computes a **rolling hash chain**:

```
hash(N) = SHA256(prev_hash + log_line_N)
```

Periodically (daily) the current hash is published to:
- Public observability dashboard (Grafana)
- A separate write-only Cloudflare Pages deployment (auditable but un-deletable)
- Potentially: a public blockchain timestamp via [OpenTimestamps](https://opentimestamps.org/) (free, deferred)

Tampering with any historical log line breaks the chain — provable to an external auditor. Implementation deferred to Phase 22+ (when warehouse + audit infrastructure stabilises).

### Cost summary

| Item | Cost |
|---|---|
| Grafana Cloud Loki Free Tier (50 GB/mo) | $0 |
| Grafana Cloud Loki Pro overage (if needed) | $8 per 100 GB/mo |
| Backblaze B2 storage (~50 GB/mo accumulating to ~500 GB at retention end) | ~$2-5/mo |
| Backblaze B2 download (only on incident investigation; rare) | $0.01/GB |
| **Baseline monthly off-host archival cost** | **$2-13** |

### Operational safeguards

- **Daily counter-check job**: Airflow DAG compares log line counts between local Loki and Grafana Cloud — drift > 1% raises alert (could indicate tampering attempt or shipper failure)
- **Weekly Object Lock audit**: confirm B2 bucket Object Lock retention is still set; alert if changed
- **Annual key rotation**: Grafana Cloud API key + B2 access key in Vault per [ADR-0038](0038-secrets-rotation-policy.md)
- **Vault stores credentials** for both Grafana Cloud and B2; vector.dev reads from Vault Agent template at startup

### What this defence still does not protect against

- **Vault compromise on all 3 hosts** before logs ship — attacker with Vault root could disable shipper config. Mitigation: Vault audit log itself ships off-host via the same vector.dev pipeline (chicken-and-egg: vector.dev started before Vault could be compromised, ships its own audit).
- **Network outage when attacker active** — buffered locally up to 5 GB; if attacker waits out the buffer, oldest logs lost. Mitigation: alerts on buffer-full conditions trigger incident response.
- **Grafana Cloud + B2 simultaneously breached** — vanishingly unlikely (independent providers, independent credentials); accepted residual risk.

### Why we did not pick

- **Datadog / Splunk / Sumo Logic**: managed, expensive, vendor lock-in. Grafana Cloud Free tier is functionally equivalent for our scale at $0.
- **AWS CloudWatch Logs**: AWS account adds operational surface; B2/Grafana Cloud give same outcome cheaper.
- **Self-hosted log archive on 4th VPS**: defeats the "off-cluster" property — if attacker compromises our VPS provider account, all hosts compromised including the "off-host" one. External provider is structurally separate.
- **Encrypted SCP to a personal home server**: not real ops infrastructure; uptime / availability concerns; not auditable.



## Consequences

**Easier:**

- **Cost-efficient log retention**: 7-year compliance retention becomes economically feasible without overprovisioning hot-path infrastructure
- **Single UI** (Grafana) for all hot-path observability — metrics, logs, traces correlated
- **Compliance-ready**: breach-investigation evidence retention satisfied; regulatory floors comfortably exceeded (see retention note) via ClickHouse cold path
- **Scales with platform**: per-tenant labels in Loki + sharding in ClickHouse; no architectural rework needed at growth
- **Reuses existing infrastructure**: ClickHouse already deployed for warehouse; no new operational surface

**Harder:**

- **Two storage systems** to maintain (Loki + ClickHouse) — already true (warehouse exists), so incremental complexity is small
- **Daily loader DAG** is yet another Airflow pipeline — needs monitoring and alerting on its own success
- **Schema discipline required** — structured-log contract enforced at code-review time; drift breaks ClickHouse loader
- **LogQL learning curve** for engineers unfamiliar with Prometheus-style query syntax — minor

## Alternatives considered

### ElasticSearch for everything

Decision rejected — ElasticSearch is already deployed for catalog search per [ADR-0092](0092-search-engine-elasticsearch-primary.md), but using it for logs at retention scale costs ~10× more storage than Loki. Hot-path query speed advantage doesn't justify it for log workloads where most queries are label-filtered (which Loki excels at).

### ClickHouse only (no Loki)

Decision rejected — ClickHouse is excellent for cold-path SQL analytics but worse than Loki for hot-path real-time tail / streaming UX. Grafana's Loki integration is cleaner than ClickHouse for incident response. Mixed system gives best of both.

### Loki only (no ClickHouse)

Decision rejected — Loki is not designed for 7-year retention; storage cost grows linearly, query performance degrades. ClickHouse's columnar compression + partition pruning is the right tool for cold-path.

### Splunk / Datadog / NewRelic / Sumo Logic (managed)

Decision rejected — managed log services are easier to operate but expensive (Datadog logs ~$1.06/GB ingested + $0.10/GB retained), which makes the 7-year evidence retention required by [ADR-0099](0099-multi-jurisdiction-breach-response.md) economically impossible at any realistic volume. They also place the retention guarantee itself inside a vendor's billing relationship rather than in Object-Lock storage we control, and they carry the usual lock-in on query language and export.

### VictoriaLogs (newer alternative to Loki)

Considered. VictoriaLogs is faster than Loki on most benchmarks and has SQL-grade query language. Decision: **stay with Loki** for now because (a) Loki has more mature Grafana integration; (b) the project already mentions Loki in the canonical stack; (c) VictoriaLogs is young (2023+) — wait for ecosystem maturity. Re-evaluate at next major architecture review.

### OpenSearch (Apache 2 fork of ElasticSearch)

Decision rejected — same trade-offs as ElasticSearch; already declined in [ADR-0092](0092-search-engine-elasticsearch-primary.md).

## See also

- [ADR-0011](0011-interaction-log-vs-audit-log.md) — interaction vs audit log distinction (audit goes to both Loki and ClickHouse for evidence)
- [ADR-0012](0012-log-payload-sanitisation.md) — PII sanitisation before logs reach the pipeline
- [ADR-0017](0017-rabbitmq-event-bus.md) — events are NOT logs; events go through RabbitMQ to consumers
- [ADR-0018](0018-opentelemetry-collector.md) — telemetry backbone (this ADR specifies the log backend it exports to)
- [ADR-0071](0071-service-decomposition-nine-services.md) — referenced log stack is now formalised here
- [ADR-0073](0073-multi-tenancy-organization.md) — `tenant_id` label drives log multi-tenancy
- [ADR-0083](0083-warehouse-star-schema-scd2.md) — warehouse schema discipline; logs follow the same pattern
- [ADR-0085](0085-airflow-data-pipeline-orchestration.md) — Loki → ClickHouse DAG hosting
- [ADR-0099](0099-multi-jurisdiction-breach-response.md) — breach-response evidence needs (the 7-year figure is our own policy, not a regulator's floor)
- [ADR-0100](0100-pii-redaction-presidio.md) — AI inference audit logs land here for algorithmic accountability
- [ADR-0103](0103-symmetric-warehouse-distribution.md) — ClickHouse cluster topology (logs use same cluster)
- [ADR-0104](0104-timezone-handling-invariant.md) — UTC timestamps in all log lines
- [ADR-0111](0111-zero-trust-security-posture.md) — OPA policies enforce per-tenant log access
