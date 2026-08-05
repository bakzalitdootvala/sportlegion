# 0031. Active-active application deployment across three regions

- **Status:** Proposed
- **Date:** 2026-04-16
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-16 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one). 2026-04-26 — Revised: three peer-class hosts (no witness) per [ADR-0086](0086-capacity-planning-baseline.md); primary in EU per [ADR-0087](0087-multi-region-data-residency.md); hybrid Nginx + HAProxy edge per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md); WireGuard inter-host transport per [ADR-0089](0089-wireguard-mesh-network.md); RAID 1 disk-level reliability per [ADR-0091](0091-disk-reliability-raid1.md); ElasticSearch primary search per [ADR-0092](0092-search-engine-elasticsearch-primary.md).

## Context

[ADR-0019](0019-postgres-ha-patroni-etcd.md) (revised) establishes a 3-node Patroni HA cluster on three peer-class hosts. The application layer needs a deployment story that complements this database-layer HA: where do application services run, how is traffic distributed, how do regions interact, and how does the system survive whole-region failures.

The motivations for active-active across three regions:

- **Phase B needs this shape anyway.** Regional sharding (Phase B in [DESIGN §Evolution](../DESIGN.md), [ADR-0087](0087-multi-region-data-residency.md)) requires three regional origins with local reads behind a geo-steering load balancer. Standing that topology up now means the later change is write-routing and schema work, not a hosting migration underneath it.
- **Forced resolution of the hard problems.** Active-active across WAN surfaces sticky sessions, cross-region cache coherence, distributed rate limiting, and WAN-bound writes. Each of them gets an explicit answer here instead of an implicit one discovered during an incident.
- **End-user latency.** A user in Mumbai served by an origin in Frankfurt pays ~250 ms round-trip on every request's first byte. A user in Mumbai served by a local origin pays ~10 ms on the TLS handshake and whatever the app logic takes.
- **Failure isolation.** A whole-region outage degrades one-third of traffic, not 100%. Users in unaffected regions notice nothing.

This ADR does **not** solve the cross-region *write* latency problem in MVP. Writes still go to a single Postgres primary (EU), and app instances on non-EU continents pay the WAN cost on every write. That is a fundamental consequence of the single-primary Postgres topology in Phase A; the real fix is regional sharding (Phase B in [DESIGN §Evolution](../DESIGN.md), [ADR-0087](0087-multi-region-data-residency.md)), which is deliberately deferred. What this ADR delivers in MVP is local *reads*, local non-database work, and regional failure isolation.

## Decision

### Topology (Phase A)

Three peer-class hosts per [ADR-0086](0086-capacity-planning-baseline.md), one in each major region, all running the full nine-service application stack:

| Host | Region | Postgres role | etcd | All 9 application services | ElasticSearch | Vault Raft | RabbitMQ |
|---|---|---|---|---|---|---|---|
| **Host A** | **EU (Frankfurt or Amsterdam)** | **Primary in Phase A** | Voter | ✅ | Cluster member | Voter | Cluster member |
| **Host B** | US (US-East or US-West) | Synchronous standby | Voter | ✅ | Cluster member | Voter | Cluster member |
| **Host C** | IN (Mumbai) | Synchronous standby + warehouse | Voter | ✅ | Cluster member | Voter | Cluster member |

**Why EU as the Phase A primary:**

- Geographically central between Americas and APAC — minimises worst-case cross-region RTT for the WAN-bound write path
- The operator is in EU (per project context); on-call response is fastest from within the same time zone
- GDPR is the most stringent applicable privacy regime; placing the primary in the EU simplifies the Phase A compliance posture per [ADR-0087](0087-multi-region-data-residency.md)
- EU-storage keeps the three GDPR jurisdictions (FR/DE/IT) closest to their users, and is also well-placed to serve the Russian-speaking diaspora concentrated in Berlin / Paris / Rome

All three hosts run the **identical** application stack — same 9 services, same nginx-sidecars, same vault-agents, same OTel collector. Symmetric configuration; no host is "special" beyond carrying the current Postgres primary lease.

### Inter-host transport: WireGuard mesh

Per [ADR-0089](0089-wireguard-mesh-network.md), the three hosts communicate over a WireGuard mesh on the `10.0.0.0/24` subnet. **All inter-host traffic is encrypted** at the network layer regardless of what the application protocols do. Postgres replication, etcd Raft, Vault Raft, RabbitMQ clustering and quorum-queue replication, MinIO site replication, mTLS-wrapped service-to-service calls — all flow over WireGuard. Public-WAN ports for these services are **closed at the firewall**.

### Edge: Cloudflare → Nginx → HAProxy → Uvicorn workers

Per [ADR-0076](0076-edge-architecture-nginx-sidecar.md) and [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md):

- **Cloudflare** sits in front of all three hosts. WAF, DNS, geo-LB with health checks, Zero-Trust Access for admin surfaces.
- **Nginx** on each host terminates TLS from Cloudflare (Cloudflare Origin Cert), enforces Cloudflare-IP allowlist, propagates real-IP, and routes by path.
- **HAProxy** on each host receives traffic from Nginx, routes to the correct service's Uvicorn worker pool. Two HAProxy instances per host with **keepalived/VIP** for HA.
- **Uvicorn workers** per service per [ADR-0076](0076-edge-architecture-nginx-sidecar.md) — 1-16 workers depending on the service.
- **Separate HAProxy DB-front** per host (port 5000 for writes, 5001 for reads) reads Patroni REST API and routes Postgres traffic to current primary / replicas.

### Cloudflare LB with geo-steering

Cloudflare Load Balancer sits in front of all three origins:

- **Pool** of three origins, one per host
- **Geo-steering rule**: route a user to the nearest healthy origin based on source IP geography
- **Health check**: `GET /health/ready` probed every 10 seconds from Cloudflare's edge. Two consecutive failures → origin drops from the pool; healthy probe for 30 seconds → reinstated
- **TLS termination** at Cloudflare; origin-side TLS with Cloudflare Origin CA certificates per [ADR-0076](0076-edge-architecture-nginx-sidecar.md)
- **Session affinity**: cookie-based for the web frontend (when it exists), so repeat requests from the same browser land on the same origin within a session. Affinity does not cross origin failures — on a primary-origin outage, affinity is abandoned and the user is re-steered

### Telegram and other messenger webhooks

Telegram delivers updates to a single public URL. Cloudflare routes by proximity to whichever origin is closest to Telegram's sending server (practically: EU for most deliveries). FSM state cannot be origin-local — a user conversation can bounce between origins. FSM lives in **shared Redis cluster** across all three hosts.

WhatsApp Business / Messenger / iMessage webhooks (per [ADR-0057](0057-multi-messenger-ingress.md)) follow the same pattern with their own provider-side proximity routing.

### Postgres write path

All writes go to the Postgres primary on Host A (EU in Phase A). Application instances on B and C connect to the **local PgBouncer sidecar**, which connects to the **local HAProxy DB-front** (per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md)), which routes to the current Postgres primary identified via Patroni REST API.

Typical WAN round-trip times over the WireGuard mesh:

- Host A local write: ~1 ms
- Host B → Host A write: 80–110 ms RTT (Americas–EU)
- Host C → Host A write: 150–200 ms RTT (APAC–EU)

Plus the synchronous-replication wait per [ADR-0088](0088-synchronous-replication-postgres.md): primary waits for at least 2 replicas to fsync — the slower of {Host B RTT, Host C RTT}. Worst-case write latency: ~200 ms for a user in APAC.

These numbers bound the achievable p99 for booking-creation on non-EU origins. A user in Mumbai booking a slot pays the WAN cost; this is a Phase-A reality. Phase B (regional sharding per [ADR-0087](0087-multi-region-data-residency.md)) is the real fix but is out of scope for this ADR. The availability-query path is largely read-local and is not affected.

### Postgres read path

Read routing logic from [ADR-0019](0019-postgres-ha-patroni-etcd.md) stands:

- **Writes and read-after-write** go to the primary (via local PgBouncer → HAProxy `:5000` → primary)
- **Publicly cacheable reads** (catalog, trainer list, location list, static availability) go to the **local Postgres replica** (via local PgBouncer → HAProxy `:5001` → local replica)

Practical consequence per host:

- A (EU): reads local primary, or local replica, both ~1 ms
- B (Americas): reads local replica (~1 ms) for cacheable reads; falls back to primary via WAN for read-after-write
- C (APAC): reads local replica (~1 ms) for cacheable reads; falls back to primary via WAN for read-after-write

### Redis topology: per-host plus shared

Redis serves two concerns that need different topologies:

1. **Host-local ephemeral cache.** Availability cache, RAG response cache, per-host response caches, search query cache, ElasticSearch query cache. Each host runs its own Redis instance. Cache misses recompute; cache coherence is not required because the underlying source state is authoritative and the cache TTL ([ADR-0008](0008-timing-and-ttl-constants.md)) already bounds staleness.

2. **Shared state across origins.** Telegram FSM state (can't be origin-local — any origin may receive the next user update), refresh-token blocklist and reuse-detection state ([ADR-0014](0014-auth-jwt-rotation.md)), distributed rate-limit counters, idempotency-key short-term records. These live in a **shared Redis cluster** with Sentinel-managed replication across the three hosts.

Topology: a Redis primary on Host A with replicas on B and C (separate lifecycle from Postgres). Writes go to the Redis primary; reads can come from local replicas where eventual consistency is acceptable.

A `SPORTLEGION_REDIS_SHARED_URL` and `SPORTLEGION_REDIS_LOCAL_URL` are separate config keys; each application picks the right client per concern.

### ElasticSearch topology

Per [ADR-0092](0092-search-engine-elasticsearch-primary.md): 3-node ES cluster spanning all three hosts. Discovery via WireGuard mesh internal addresses. Primary + replica shards distributed by ES auto-balancing.

`sportlegion_search` instances on each host connect to the local ES node when possible (low latency) and fall back to remote nodes if local is unhealthy.

### Vault topology

Per [ADR-0077](0077-secrets-management-vault.md): 3-node Vault Raft cluster across all three hosts. Auto-unseal via Vault **Transit seal** against a separate small seal-Vault instance (which is itself Shamir-unsealed by hand on cold start). Each application service connects to its **local** Vault Agent, which in turn connects to the local Vault node (or fails over to a remote node if local is unhealthy).

### RabbitMQ topology

Per [ADR-0079](0079-rabbitmq-topology.md): **one RabbitMQ cluster, three nodes, one per host** — the same shape as etcd, Vault Raft and ElasticSearch in the table above, and for the same reason. Quorum queues have three members; a publish is acknowledged once two of three have persisted it, so the loss of any single host leaves quorum intact and the event bus running.

There are **no federation links**. A single cluster means every node sees every exchange and every queue, so cross-host propagation is a queue binding rather than a configured link.

Services connect to their **host-local** node, with the other two as failover endpoints, and `queue-leader-locator = client-local` keeps each queue's leader on the host that declared it. When a region grows to multiple hosts in Phase B/C, that is the point at which per-region clusters with federation between them becomes the right shape.

### Distributed rate limiting

A `slowapi` limiter backed only by host-local Redis gives an attacker 3× the intended burst (one bucket per host). The rate-limit backing store is the **shared Redis** described above. The cost is ~50-200 ms cross-region hop on a rate-limit check from B or C; that cost is absorbed by already-noisy HTTP request latency. Fail-open remains in effect per [ADR-0006](0006-fail-open-for-auxiliary-systems.md): if shared Redis is unreachable, the rate limiter returns "allowed" rather than blocking all traffic.

### Alembic migrations in active-active

Exactly one application instance must run migrations at startup; the others must wait. Mechanism: a Postgres advisory lock keyed on the migration target.

```
async def maybe_run_migrations(conn):
    got_lock = await conn.fetchval("SELECT pg_try_advisory_lock($1)", MIGRATION_LOCK_KEY)
    if got_lock:
        try:
            await run_alembic_upgrade()
        finally:
            await conn.fetchval("SELECT pg_advisory_unlock($1)", MIGRATION_LOCK_KEY)
    else:
        await wait_for_head_revision(conn)
```

This composes correctly with the expand-contract discipline from [ADR-0007](0007-migration-safety-policy.md): even if two instances race, only one actually mutates schema; the other waits for the expected head revision to appear. Per-service migration lock keys per [ADR-0072](0072-database-per-service.md), since each of the six application databases has its own Alembic tree.

### Rolling deployment across three active origins

Pre-requisite for the deployment pattern: every origin must be drainable without losing in-flight work.

1. **Drain A.** Cloudflare LB origin weight A → 0 (users re-steered to B/C)
2. **Wait** for A's in-flight requests to complete (configurable drain timeout, default 60s). Long-running requests (SSE streams, WebSocket connections in `sportlegion_realtime`) are given a `Retry-After` and allowed to reconnect.
3. **Deploy** new application image on A
4. **Health check** A until `/health/ready` returns green consistently for 30 seconds
5. **Restore** A's origin weight
6. **Repeat** for B, then for C

If A is the current Postgres primary, an additional pre-step issues `patronictl switchover` to move primary to B (or C) before draining A — avoids unnecessary Postgres failover during deployment.

Total rolling deploy: roughly 8–15 minutes depending on drain timeouts. The sequence is scripted (`ops/deploy/rolling.sh`) and runs from GitHub Actions against the three hosts via environment-scoped SSH keys. A deploy that fails health check on one origin halts the rollout and leaves the other two on the previous version — partial deployments are bounded, not fatal.

### Observability per host

Every Prometheus metric gains a `host_id` label — `eu`, `americas`, `apac`. Every structured log carries the same field. Grafana dashboards default to "sum across hosts" but filter cleanly by host. Three user-visible signals matter to an on-call operator:

- **"Is the load distributed evenly?"** — RPS per host over time
- **"Is one host slower than the others?"** — p99 per host on key endpoints
- **"Is any host failing its health check?"** — separate panel showing Cloudflare-observed health vs. origin-reported health (discrepancies indicate network-layer issues that the origin itself does not see)

Alert tiers per [docs/quality-targets.md](../quality-targets.md), with rules gaining host-scoped variants: "error rate elevated on host B" is a warning (one third of traffic affected); "error rate elevated on all three hosts" is critical.

### Failure isolation properties

- **One host down.** LB re-steers, two-thirds of traffic latency unchanged, one-third briefly served from a more distant origin. Postgres HA: if the lost host was primary, Patroni promotes another within ~30s per [ADR-0019](0019-postgres-ha-patroni-etcd.md); apps on remaining hosts continue.
- **Two hosts down.** One origin carries all traffic. Degraded but functional. Postgres quorum (1 of 3) is lost — write-block per sync-replication policy in [ADR-0088](0088-synchronous-replication-postgres.md). Read-only operation continues.
- **Shared Redis down.** Rate limiting fails open per [ADR-0006](0006-fail-open-for-auxiliary-systems.md), FSM writes fall back to process memory (state loss on restart), refresh-token reuse detection degrades to "allow once, observe".
- **WAN partition between continents.** Cloudflare keeps routing to whichever origin is reachable from the user; app-to-Postgres write path from the isolated origin fails until the partition heals. To be documented in `docs/runbooks/wan-partition-investigation.md`.
- **Single disk on one host fails.** RAID 1 per [ADR-0091](0091-disk-reliability-raid1.md) absorbs the failure with no operational impact; replace disk at convenience.

### Cost framing

Per [ADR-0086](0086-capacity-planning-baseline.md): three peer-class hosts at 8 vCPU / 32 GB / 400 GB NVMe / 32 TB bandwidth, ~$25-60/month each. Total compute: $75-180/month. Plus:

- Cloudflare on the free or Pro tier — sufficient at the reference deployment's scale
- Off-site backup storage (B2 / equivalent low-cost): ~$1-5/month
- Off-cloud disaster-recovery copy: ~$5-20/month
- Third-party API spend (OpenAI, Cohere, Stripe sandbox, etc.): ~$50-100/month at reference-deployment traffic levels

**Total monthly all-in operational cost: ~$130-300/month** at MVP traffic levels — within the cost envelope from [docs/quality-targets.md](../quality-targets.md).

## Consequences

**Easier:**

- Real geographic load distribution. End-user latency on reads becomes a feature (local origin), not a tax (transcontinental hop every time)
- Regional outage (a whole continent's network glitch) degrades one-third of traffic, not 100%
- Running three active origins forces every cross-region assumption — cache coherence, shared rate-limit state, session affinity — to be resolved explicitly instead of left implicit
- Phase B (regional sharding from [DESIGN §Evolution](../DESIGN.md) and [ADR-0087](0087-multi-region-data-residency.md)) inherits the same topology; when `home_region`-based write routing activates, the hosts and the LB are already in the right shape
- Symmetric three-peer Postgres + etcd + Vault per [ADR-0019](0019-postgres-ha-patroni-etcd.md) means simpler operational story than the previous "witness-asymmetric" topology

**Harder:**

- WAN-bound writes from non-EU origins dominate booking-creation latency. Not fixable within this ADR; fixed by Phase B
- Sync-replication ([ADR-0088](0088-synchronous-replication-postgres.md)) adds the slower replica's RTT to every commit
- Three separate hard problems — distributed rate limiting, shared FSM state, session affinity — each require their own consistent answer
- Rolling deployment across three active origins is choreography, not a single command. It must be scripted, tested, and documented
- Debugging cross-region issues requires network-aware thinking. "The server is slow" is no longer the right mental model; "the path from host C to Postgres primary on host A is slow" is
- Cost rises noticeably (3-5× a single-host baseline)
- A load-test failover scenario ([ADR-0030](0030-load-testing-methodology.md)) now has several variants: primary-host outage, WAN-partition, shared-Redis outage, dual-replica-loss. All deserve runbooks

## Alternatives considered

### Single active origin (HA only, two-host failover)

The simpler option from earlier ADR revisions. Cheaper, fewer moving parts, no WAN-write concerns. Rejected because it fails both stated goals: users outside the EU keep paying a transcontinental hop on every read, and a whole-region outage becomes a total outage instead of a one-third degradation.

### Witness-asymmetric topology (the previous decision)

Two Postgres + one etcd-only host. Saves ~$25-40/month on the witness's lower-spec hardware. Decision superseded per [ADR-0086](0086-capacity-planning-baseline.md) — funding peer-class hardware was committed; symmetric topology gives stronger HA and simpler operations.

### Full regional sharding (Phase B from [DESIGN §Evolution](../DESIGN.md))

The proper fix for WAN-write latency: each region owns a subset of users, each has its own Postgres primary, catalog data replicates across regions via an outbox pattern per [ADR-0087](0087-multi-region-data-residency.md). 10× bigger undertaking than this ADR — schema changes, user-data isolation, cross-region replication, JWT region-claim routing. Deliberately deferred until real traffic justifies it.

### CDN-only geo-acceleration (static asset caching, app stays single-origin)

Cloudflare already caches static assets and selected public GET endpoints with short TTLs. This helps, but does not reduce write latency or application-level latency for authenticated traffic. A complement to active-active, not a substitute.

### Managed multi-region database (Spanner, Aurora Global, CockroachDB)

The clean commercial answer: let the database handle cross-region replication and failover. Adds vendor lock-in and recurring cost, and moves the consistency and failure model inside a proprietary system — behaviour under partition becomes the vendor's documented promise rather than something this deployment can inspect, test, and tune. A commercial deployment could substitute a managed store behind the same application architecture without touching the services.

### Two-host active-active with a third cold standby

A middle ground: two hosts active, one hot-standby (healthy but not in the LB pool). Saves some LB traffic-splitting effort. Loses the three-continent latency argument. Rejected: the point is three active origins.
