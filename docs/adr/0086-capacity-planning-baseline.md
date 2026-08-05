# 0086. Capacity planning baseline — three-host topology with full-spec nodes

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0031](0031-active-active-application-deployment.md) targets a three-host active-active topology. Earlier sketches assumed a "two-Postgres-plus-witness" arrangement where the third node was a lightweight etcd-witness without Postgres or applications. With the nine-service decomposition from [ADR-0071](0071-service-decomposition-nine-services.md), full HA requirements from the SLO targets in [docs/quality-targets.md](../quality-targets.md), synchronous replication from [ADR-0088](0088-synchronous-replication-postgres.md), and operator commitment to fund three peer-class hosts, the witness-asymmetry no longer makes sense.

This ADR fixes the **per-host hardware baseline** and the **workload-to-host distribution** at the platform's design phase, so that:

1. The bill-of-materials for procurement is unambiguous
2. Resource budgets per service are derivable
3. Future load-test results in Phase 20 have a baseline to compare against
4. Cost projections are realistic

The numbers below describe the **reference-deployment baseline** for the reference deployment's operations. Phase B / Phase C deployment evolutions per [DESIGN.md](../DESIGN.md) will require capacity re-planning — this ADR is the starting point, not the ceiling.

## Decision

### Per-host hardware baseline

Three hosts, **identical specification**, deployed as peer-class nodes:

| Resource | Per-host | Rationale |
|---|---|---|
| **vCPU** | 8 cores | Sufficient for 9 application services + Postgres + Redis + RabbitMQ + Vault + ElasticSearch + ClickHouse-on-warehouse-host concurrent workloads with headroom for spikes |
| **RAM** | 32 GB | Postgres `shared_buffers` ~25% (8 GB) + per-service RAM (9 services × ~1-2 GB each) + Redis + RabbitMQ + observability stack + OS cache |
| **Storage** | 400 GB NVMe SSD | Postgres data files (per-database with replication overhead) + ClickHouse partitions + RabbitMQ persistent queues + MinIO object replicas + container layers + logs |
| **Bandwidth** | 32 TB/month | Generous for replication traffic (Patroni WAL streaming, MinIO site replication, RabbitMQ quorum-queue replication), inter-service mTLS traffic, observability exports |
| **Network** | 1 Gbps minimum, 10 Gbps preferred | Cross-region latency dominates over throughput; minimum 1 Gbps acceptable, 10 Gbps gives ample headroom for backup and replication |
| **CPU class** | Modern x86-64 with AVX2 | Required by ClickHouse vectorised query engine, BGE-reranker self-hosted CPU inference fallback, JSON-heavy serialisation |
| **Virtualisation** | KVM-based VPS (or dedicated metal) | KVM provides predictable performance for HA workloads; over-provisioned shared hosting is rejected for production tier |

**Three identical hosts × these specs** = the minimum viable hardware footprint for the nine-service platform under the synchronous-replication policy in [ADR-0088](0088-synchronous-replication-postgres.md).

**These numbers are a real purchasable plan, not a wish list.** The row values above match **Hostinger's KVM 8** tier specification for specification — 8 vCPU, 32 GB, 400 GB NVMe, 32 TB bandwidth, KVM virtualisation — and Hostinger is the provider named in [ADR-0118](0118-terraform-third-party-iac.md) and [ADR-0112](0112-host-hardening-firewall-docker.md). Stating the provenance matters for two reasons. First, a capacity baseline that cannot be bought is a target rather than a plan, and every downstream figure in [cost-model.md](../cost-model.md) is derived from it. Second, the provider's region footprint covers the EU, the USA and **India (Mumbai)** — which is what makes the region set of [ADR-0087](0087-multi-region-data-residency.md) satisfiable from a single vendor, with identical instance behaviour across the three members of every stretched quorum in this architecture.

The dependency runs one way: **the plan was chosen because it meets the requirements derived below, not the requirements written to match the plan.** If Hostinger's tiers change, the reasoning in the following sections is what stays, and the tier is re-selected against it.

### Why eight cores per host

The sustained CPU demand at the reference deployment's scale is approximately:

- Postgres on primary: 1-3 cores under booking-traffic load (heavy on JSON serialisation, RLS policy evaluation, exclusion-constraint checks)
- Postgres replicas: 0.5-1 core (mostly WAL replay)
- All nine application services with their default worker counts per [ADR-0076](0076-edge-architecture-nginx-sidecar.md): peak of 6-8 cores combined under realistic load (most worker processes are I/O-bound, not CPU-bound, but TLS termination, JSON parsing, and Pydantic validation accumulate)
- ClickHouse on the warehouse-designated host (one of three): 2-4 cores under analytical query bursts
- RabbitMQ + Redis + Vault: 1-2 cores combined steady-state
- nginx sidecars × 9 + OpenTelemetry Collector + Vault Agent + log shippers: < 1 core combined

Total demand under **realistic** reference-deployment load: 6-10 cores per host. Eight cores is the minimum viable; a 16-core upgrade path is available when load-tests in Phase 20 show sustained > 70% utilisation.

### Why 32 GB RAM per host

The active-set memory consumption:

| Component | RAM budget |
|---|---|
| Postgres `shared_buffers` (~25% of host RAM, conservative) | 6-8 GB |
| Postgres per-backend memory (`work_mem` × concurrent backends) | 2-4 GB |
| Application services (9 services × 1-2 GB resident) | 9-18 GB |
| ClickHouse (warehouse host only) | 4-8 GB |
| ElasticSearch node (JVM heap + Lucene off-heap; 3-node cluster per [ADR-0031](0031-active-active-application-deployment.md)) | 3-6 GB |
| Redis (pub/sub + caches) | 2-4 GB |
| RabbitMQ (in-flight messages, queue indexes) | 2-4 GB |
| Vault Raft cluster member | 1-2 GB |
| etcd member | 0.5-1 GB |
| MinIO | 0.5-1 GB |
| nginx sidecars × 9 + HAProxy | 0.5-1 GB |
| OS + filesystem cache | 2-4 GB |
| Observability agents (OTel Collector, Promtail) | 1 GB |

**Sum** at peak: **33-62 GB** on the warehouse-designated host (which carries ClickHouse), **29-54 GB** on the others.

That range does not fit 32 GB, and the ADR states it plainly rather than rounding it away:

- The **floor** of the range is what 32 GB is sized for. Every component's lower bound is its steady-state resident set at reference-deployment load, and at that load a non-warehouse host lands within a gigabyte or two of the budget.
- The **ceiling** is a deliberate, known over-commit. It is the sum of every component simultaneously at *its own* peak — Postgres in a large `work_mem` sort, ClickHouse mid-analytical-burst, all nine services at their upper resident bound, ES merging segments. Those peaks are not correlated in practice, and Linux over-commits page cache and JVM/Erlang heap reservations that are mapped but untouched. Sizing for the sum of uncorrelated peaks would mean buying 64 GB to leave half of it idle.
- What that buys is a **real risk, named**: if the peaks *do* coincide, the OOM-killer picks the victim, and its heuristic favours the largest RSS — which is Postgres or ClickHouse, the two processes whose death is most expensive. The mitigation is not headroom but explicit limits: per-container `mem_limit` per Rule 4 below, `oom_score_adj` biased away from Postgres, and a Prometheus alert on host memory above 85% for 10 minutes.

Two rows dominate the total and are the easiest to under-count: the **nine** application services at 1-2 GB each, and the **ElasticSearch node** that [ADR-0092](0092-search-engine-elasticsearch-primary.md) puts on every host. Together they are 4-10 GB — the difference between a budget that fits and one that does not.

**The warehouse-designated host is therefore the first candidate for the 64 GB tier**, not a hypothetical future one: it is the only host carrying ClickHouse, and it is the only host whose floor (33 GB) already exceeds the 32 GB baseline. Treat 32 GB on the warehouse host as a Phase-A concession to be retired when load-tests in Phase 20 produce real numbers; the other two hosts stay at 32 GB until application memory pressure shows up in Prometheus.

### Why 400 GB NVMe SSD per host

Storage breakdown:

| Component | Storage budget |
|---|---|
| Postgres data files (all six databases, replicated) | 80-120 GB |
| Postgres WAL archive (rolling, capped via `wal_keep_size`) | 20 GB |
| ClickHouse partitions on warehouse host (raw + staging + marts, columnar compressed) | 80-160 GB |
| RabbitMQ persistent queues + DLX retention | 20-40 GB |
| MinIO site-replica storage (object replicas across three hosts) | 40-80 GB |
| Vault Raft snapshots (rolling, hourly) | 5-10 GB |
| Container layers + image cache | 20-40 GB |
| Logs (Loki retention + audit logs + nginx access logs before shipping) | 20-40 GB |
| OS + tooling | 10 GB |

**Sum**: 295-520 GB. 400 GB is the median — close enough to the budget that Phase 20 load-tests will validate the assumption; large enough that a few months of operation does not exhaust capacity.

**NVMe over SATA SSD is not optional** — Postgres write latency under synchronous replication ([ADR-0088](0088-synchronous-replication-postgres.md)) scales linearly with disk fsync latency. NVMe halves the per-write fsync time vs SATA SSD, directly improving write throughput and reducing replication lag.

### Workload distribution across three hosts

Three peer-class hosts, distributed as follows:

| Component | Host A (primary region) | Host B (secondary region) | Host C (tertiary region) |
|---|---|---|---|
| **Postgres node** | ✅ (primary in MVP) | ✅ (sync standby) | ✅ (sync standby) |
| **Patroni** | ✅ | ✅ | ✅ |
| **etcd member** | ✅ | ✅ | ✅ |
| **PgBouncer (per-database pools)** | ✅ | ✅ | ✅ |
| **All 9 application services** | ✅ | ✅ | ✅ |
| **nginx sidecars per service** | ✅ | ✅ | ✅ |
| **Redis cluster member** | ✅ | ✅ | ✅ |
| **RabbitMQ cluster member** (one node per host, single stretched cluster) | ✅ | ✅ | ✅ |
| **Vault Raft cluster member** | ✅ | ✅ | ✅ |
| **MinIO node (site replication)** | ✅ | ✅ | ✅ |
| **OpenTelemetry Collector** | ✅ | ✅ | ✅ |
| **Vault Agent (one per service)** | ✅ | ✅ | ✅ |
| **HAProxy (with keepalived/VIP)** | ✅ | ✅ | ✅ |
| **WireGuard mesh peer** | ✅ | ✅ | ✅ |
| **Qdrant** | ✅ (active) | replica | replica |
| **ClickHouse** | replica | replica | ✅ (active warehouse node) |
| **Airflow scheduler / webserver / triggerer** | — | — | ✅ (warehouse host) |
| **Airflow Celery workers** | ✅ | ✅ | ✅ (multi-host workers) |
| **Debezium Connect** | — | — | ✅ (warehouse host) |

**Why warehouse stack on Host C:** Host C is the "warehouse-flavoured" host. ClickHouse + Airflow + Debezium concentrate there because their workload spikes (dbt builds, ML retraining, batch reverse-ETL) are best isolated from transactional traffic on A and B. Hosts A and B keep ClickHouse replicas only — read-only mirrors for HA.

### Cost envelope

At MVP scale, three peer-class VPS-grade hosts (8 vCPU / 32 GB / 400 GB NVMe / 32 TB bandwidth class) typically cost **$25-60 per host per month** at competitive providers (depending on region, contract length, and whether dedicated or shared-infrastructure). Total monthly infrastructure cost at this baseline: **$75-180/month** for compute, plus negligible costs for DNS / Cloudflare (free tier sufficient at this scale) / object storage egress.

This is comfortably within the deployment's cost envelope for sustained months-long operation.

### When to scale

Triggers for upgrading hardware tier:

- Sustained Postgres `shared_buffers` cache hit ratio < 95% (RAM pressure)
- Sustained CPU utilisation > 70% across any host
- Disk usage > 80%
- WAL replication lag growing under load (network or disk bottleneck)
- ClickHouse query queue depth growing (compute/RAM pressure on warehouse host)
- Application response-time p95 violation versus targets in [docs/quality-targets.md](../quality-targets.md)

Triggered upgrades are tier-jumps: **8 cores / 32 GB / 400 GB → 16 cores / 64 GB / 800 GB**. A single tier doubles capacity at roughly 2× cost — order-of-magnitude predictable.

### When to add hosts (vs upgrading)

A fourth host is added when:

- The warehouse workload on Host C threatens transactional service quality (i.e. ClickHouse should be on its own host)
- Active-active expansion to a fourth geography becomes commercially justified (Phase B/C from [DESIGN.md](../DESIGN.md))
- Read-replica scale-out for booking is needed beyond what two replicas provide

Host count is evolved more aggressively than per-host capacity until the operational floor (3 hosts for HA quorum) is significantly exceeded.

### Backup and snapshot capacity

The 400 GB on-host budget does **not** include long-term backup storage. Backups go to **off-host object storage**:

- **Hot backups** (last 7 days): MinIO site-replicated across the three hosts; storage cost is amortised by the existing 400 GB budget
- **Warm backups** (8-30 days): Off-site object storage (e.g. Backblaze B2 or equivalent low-cost provider); costs ~$0.005-0.01/GB/month — a 200 GB warm backup retention is ~$1-2/month
- **Cold backups** (31-365 days): Glacier-class archive; costs ~$0.001/GB/month — negligible
- **Off-cloud copies** (defence against single-cloud incidents per [ADR-0077](0077-secrets-management-vault.md)): replicated to a second cloud or on-premises archive, monthly

Backup costs add < $20/month to the total infrastructure budget at the reference deployment's scale.

## Consequences

**Easier:**

- **Concrete procurement target.** "Three peer-class hosts at 8/32/400/32TB-bandwidth class" is a tractable purchase decision.
- **Per-component RAM/CPU budgeting** is grounded in a known-host capacity rather than abstract handwaving.
- **Load-test in Phase 20 has clear baseline** — pass/fail relative to actual deployed hardware, not aspirational targets.
- **Cost transparency.** Total monthly opex is bounded and predictable — the deployment can run for months without a budget surprise.

**Harder:**

- **No dedicated warehouse host.** ClickHouse + Airflow concentrate on Host C, which means Host C carries asymmetric load. Mitigated by accepting that Host C is "warehouse-flavoured" and provisioning slightly more aggressive observability there.
- **Hardware-tier ceilings exist.** When MVP outgrows 8/32/400-class hosts, a hardware migration is required — not a config tune. This is acceptable given the predictable upgrade path (tier jumps).
- **Over-provisioning hidden inefficiencies.** When all three hosts run all nine services, low-traffic services (e.g. realtime in MVP) carry full Vault Agent + nginx + Uvicorn footprint on each host. Acceptable cost for symmetry; revisited if multi-tenant scale exposes per-service cost asymmetry.

## Alternatives considered

### Witness-asymmetric topology (2 Postgres hosts + 1 lightweight witness)

Decision rejected per operator commitment to fund three peer-class hosts and per the SLO requirements in [docs/quality-targets.md](../quality-targets.md). Witness asymmetry saves modest cost (the witness host can be a $5/month VM) but creates operational asymmetry — the third host cannot serve traffic at all, so only two of three hosts carry load. With three peer hosts, all three serve traffic continuously: **serving capacity rises by 50%** (two hosts to three), and the failure of any one host costs a third of capacity instead of a half.

### Heterogeneous hosts (one big + two small)

A "big primary" with high specs + two "small replicas" with lower specs. Decision rejected because:

- Synchronous replication ([ADR-0088](0088-synchronous-replication-postgres.md)) requires replicas to keep up with primary's write rate; smaller replicas become the throughput bottleneck
- Failover to a smaller replica means cluster capacity drops by ~50% during a primary outage
- Deployment artefacts and configuration become per-host instead of uniform — operationally heavier

Identical hosts win for HA setups.

### Dedicated warehouse host (4 hosts total)

A fourth host purely for ClickHouse + Airflow + Debezium, leaving Hosts A/B/C symmetric for transactional workload. Decision deferred — adds 33% to infrastructure cost for moderate benefit at the reference deployment's scale. Re-evaluate when warehouse query load exceeds ~30% of Host C capacity (Phase 22 metrics).

### Larger single host with virtualisation

One large physical machine running KVM with three virtualised hosts. Decision rejected because:

- Single-machine failure brings the whole cluster down — defeats the HA goal
- No geographical distribution — a city-wide power outage takes everything offline
- With every origin behind one uplink, the geo-steering load balancer has nothing to steer between — the end-user latency argument in [ADR-0031](0031-active-active-application-deployment.md) collapses with it

Three physical hosts across three network providers and regions is non-negotiable for this topology.

### Cloud-managed (AWS RDS + EKS + ElastiCache)

Managed services for everything. Decision rejected per [ADR-0031](0031-active-active-application-deployment.md) bare-host commitment — vendor lock-in, opaque cost growth at scale, and a failover model that cannot be inspected or drilled on our own terms.
