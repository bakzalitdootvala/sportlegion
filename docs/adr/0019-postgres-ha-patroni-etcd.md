# 0019. Postgres HA via Patroni + etcd with three peer-class nodes

- **Status:** Proposed
- **Date:** 2026-04-09
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-09 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one). 2026-04-26 — Revised: topology shifts from "2 Postgres + 1 witness" to **three peer-class Postgres nodes** per [ADR-0086](0086-capacity-planning-baseline.md); Patroni version pinned to 4.1.2; etcd watch API made explicit; synchronous replication policy referenced ([ADR-0088](0088-synchronous-replication-postgres.md)); WireGuard mesh as transport per [ADR-0089](0089-wireguard-mesh-network.md); HAProxy + keepalived for primary discovery per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md).

## Context

The booking system is only as available as its database. The MVP runs on one primary host, which means one process, one disk, and one network interface between a user and their booking history. A single motherboard fault, a noisy neighbour, a runaway migration, or a kernel upgrade is enough to take the site down. The expected recovery time from "detect" to "restored" on a cold backup is on the order of hours.

Three available hosts now sit in three different regions per [ADR-0086](0086-capacity-planning-baseline.md), all peer-class (8 vCPU / 32 GB RAM / 400 GB NVMe each — see that ADR for the per-host envelope). The earlier "asymmetric two-Postgres-plus-witness" topology is replaced by **three full Postgres + Patroni + etcd nodes**, which gives a stronger HA posture without operational asymmetry.

The commonly cited approaches:

1. **Single primary, periodic pg_dump backups.** What the MVP started as. Zero HA.
2. **Streaming replication, manual failover.** One primary, one replica, humans promote on incident. Low operational complexity; recovery time bounded by operator response and SSH availability — minutes to hours.
3. **Patroni + etcd 3-node quorum.** Automated leader election, automated failover, split-brain protection via Raft consensus. Recovery time 15-30 seconds; operational complexity higher.

Option 3 is the right answer for a system that claims high availability. An availability target whose recovery path depends on a human being awake, reachable, and able to SSH is a target in name only. Raft-backed leader election with split-brain protection turns the recovery-time number into something that can be measured, drilled, and regressed against.

## Decision

We run a **three-node Patroni cluster** with a **three-node etcd quorum** across three peer-class hosts. All three hosts run Postgres + Patroni + etcd as full peers — no witness asymmetry. **Patroni version is pinned to 4.1.2** (latest stable as of decision date).

### Nodes

| Host | Postgres | etcd | Region |
|---|---|---|---|
| Host A | Patroni-managed Postgres (initial primary) | Voting member + leader-election participant | EU (primary in Phase A per [ADR-0031](0031-active-active-application-deployment.md), [ADR-0087](0087-multi-region-data-residency.md)) |
| Host B | Patroni-managed Postgres (synchronous standby) | Voting member | Americas |
| Host C | Patroni-managed Postgres (synchronous standby) | Voting member + warehouse-flavoured workload per [ADR-0086](0086-capacity-planning-baseline.md) | APAC |

Each host's Postgres holds **all seven per-service databases** per [ADR-0072](0072-database-per-service.md): `sportlegion_booking_db`, `sportlegion_payments_db`, `sportlegion_notifications_db`, `sportlegion_search_db`, `sportlegion_warehouse_metadata_db`, `sportlegion_marketing_db`, optional `sportlegion_realtime_db`. Patroni manages the cluster as a whole — failover moves all databases together.

### Why three full peers and not "two + witness"

The earlier ADR revision used a witness-style setup (2 Postgres + 1 etcd-only host). With three peer-class hosts:

- **Stronger HA**: any single-host failure leaves 2 healthy Postgres nodes; the cluster can lose **any** host without data loss
- **Symmetric configuration**: same provisioning, same monitoring, same runbooks across all hosts; reduced cognitive load
- **Active-active capacity**: all three hosts serve application traffic per [ADR-0031](0031-active-active-application-deployment.md); the witness setup would have left one-third of capacity unused
- **No special-case logic** in deployment automation for the "small one"

The cost is hardware spend on the third host's Postgres workload — accepted per the [ADR-0086](0086-capacity-planning-baseline.md) economics.

### etcd configuration

etcd version: **3.5.x** (LTS line). Each member runs on its host on the WireGuard private network per [ADR-0089](0089-wireguard-mesh-network.md):

- **Peer URLs** (etcd-to-etcd Raft traffic): `https://10.0.0.1:2380`, `https://10.0.0.2:2380`, `https://10.0.0.3:2380`
- **Client URLs** (etcd-to-Patroni / etcd-to-other-tooling): `https://10.0.0.X:2379`
- **TLS** between members (in addition to WireGuard transport encryption — defence in depth at protocol level too)

### Why three etcd voters

Raft requires an odd number of voting members to provide a majority and avoid split-brain. With two voters, a network partition produces two isolated nodes, each of which is "half" the cluster and neither can safely make progress. The third voter creates deterministic outcomes: the side with the majority wins, the other side steps down.

### etcd watch API for Patroni leader discovery

Patroni does not poll etcd for cluster state — it uses **etcd's watch API** (gRPC streaming with long-lived connections):

- Each Patroni daemon opens a watch on `/patroni/<cluster-name>/leader` key at startup
- When the leader's lease expires or a new leader writes itself, etcd **pushes** the change down the watch connection — no polling delay
- Latency from leader-change event to Patroni reaction: < 100 ms (just the WireGuard round-trip)
- This is the foundation of Patroni's "fast failover" — it is event-driven, not poll-driven

The watch API is also used by:

- **HAProxy DB-front** per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md) — watches the leader key to know which Postgres to route writes to
- **PgBouncer monitoring** — for fast detection of leader changes (PgBouncer itself does not natively use the watch; an auxiliary service updates PgBouncer config on leader change)
- **Operator tooling** (`patronictl list`) for live cluster state

### Cross-continent latency tuning

The three hosts are on three continents. Expected round-trip times over WireGuard mesh:

- Host A (EU) ↔ Host B (Americas): ~80-110 ms
- Host A (EU) ↔ Host C (APAC): ~150-200 ms
- Host B (Americas) ↔ Host C (APAC): ~150-200 ms (transpacific routes through US-West)

etcd's default heartbeat interval (100 ms) and election timeout (1 s) assume same-datacentre latency. On cross-continent links they cause spurious leader elections. Tuned values:

- `heartbeat-interval: 500ms`
- `election-timeout: 5s`

500 ms heartbeats accommodate 200 ms tail latency comfortably; a 5 s election timeout gives Raft enough room to converge under brief network wobbles. The trade-off is slightly slower failover detection — 5 s instead of 1 s on the etcd side — which is dominated anyway by the `pg_rewind` step that may follow on a recovered ex-primary.

### Synchronous replication

Per [ADR-0088](0088-synchronous-replication-postgres.md), Postgres uses synchronous replication with `synchronous_standby_names = 'ANY 2 (host_b_postgres, host_c_postgres)'` — primary waits for at least 2 replicas to fsync WAL before commit. This guarantees RPO = 0 in the sport-health domain. See ADR-0088 for the policy detail and failure-mode handling.

### PgBouncer placement

PgBouncer runs on **every host**, colocated with that host's local Postgres. The application connects to `localhost:6432`. PgBouncer reads the current leader (via HAProxy DB-front per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md), which itself watches Patroni REST API) and routes writes accordingly. Per-database pools enforced per [ADR-0072](0072-database-per-service.md) for noisy-neighbour isolation across services.

### HAProxy + keepalived for primary discovery

Application services do **not** query Patroni REST API directly. Instead, per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md):

- Application connects to local PgBouncer
- PgBouncer connects to local HAProxy "DB-front" (port 5000 for writes, 5001 for reads)
- HAProxy health-checks Patroni REST `/primary` and `/replica` endpoints across all three hosts
- HAProxy routes to whichever Postgres currently responds with HTTP 200 to the relevant endpoint
- VIP-managed HAProxy HA (keepalived) ensures HAProxy itself is not a single point of failure

When Patroni promotes a new primary, the change propagates: etcd watch pushes to Patroni daemons → Patroni updates HAProxy via REST poll → HAProxy switches routing → next PgBouncer connection lands on new primary. End-to-end propagation: < 5 seconds typically.

### Failover scenarios

1. **Primary host (Host A) crashes.** Host A's Patroni cannot refresh its etcd leader-lease. Lease expires after TTL (30 s, set in `dcs.yaml`). Hosts B and C (2/3 quorum) elect a new leader via Raft. Patroni on the new leader promotes its Postgres. HAProxy DB-front detects the change via Patroni REST poll. PgBouncers on all hosts reconnect to new primary. **End-to-end RTO: 15-30 seconds.** Application sees a brief 5xx blip during transition.
2. **Replica host (Host B or C) crashes.** No failover triggered (primary still alive). Cluster loses one synchronous standby; Patroni reduces `synchronous_standby_names` to `ANY 1 (remaining_replica)`. Writes continue with single sync ack — RPO = 0 still preserved. Alert fires; operator schedules host recovery.
3. **Two replicas crash simultaneously.** Per [ADR-0088](0088-synchronous-replication-postgres.md) **fail-closed** policy: writes block. Read-only operation continues. Operator runbook: investigate, restore at least one replica, optionally degrade to local-only fsync (to be documented in `docs/runbooks/postgres-replicas-down.md`).
4. **Network partition isolating one host.** Isolated host loses quorum (1/3 voters), steps down, becomes read-only on its side. Other two hosts (2/3 majority) continue normal operation. Healing rejoin: isolated host re-streams WAL from new leader, eventually rejoins as replica. Patroni's `pg_rewind` may be invoked if WAL diverged.
5. **Whole-region outage (1 of 3).** Same as case 1 (if primary is in the lost region) or case 2 (if primary remains). Cluster operates at 2-of-3 until the third region recovers.

### Read routing

Patroni owns leader election; it does not own read routing. We split reads and writes explicitly in the application:

- **Writes and read-after-write** (booking creation, admin actions) go to the primary pool via PgBouncer's writer URL → HAProxy `:5000` → current primary
- **Publicly cacheable reads** (catalog, trainer list, location list) go to the replica pool via PgBouncer's reader URL → HAProxy `:5001` → any healthy replica

SQLAlchemy is configured with two engines: `write_engine` binds to the primary pool, `read_engine` to the replicas. Route selection is a FastAPI dependency (`Depends(get_write_session)` vs `Depends(get_readonly_session)`) decided per endpoint. Mixing read and write in a single request path uses the write engine.

### Backups

Per-database backups run on a non-primary node (preferably whichever has lowest network distance to backup storage):

- **WAL-G** continuously streams WAL to object storage (MinIO site-replicated + off-site copy)
- **pgBackRest** takes daily full backups
- Restore drills monthly per [docs/quality-targets.md](../quality-targets.md)
- Backup I/O never touches the primary; replica's CPU and network bear the cost

### Disk reliability

Each host uses RAID 1 mirroring per [ADR-0091](0091-disk-reliability-raid1.md) — single-disk failure within a host does **not** trigger Patroni failover. Failover is reserved for whole-host failures.

### Documentation and runbooks

- `docs/runbooks/postgres-failover-investigation.md` — what to check when failover fires
- `docs/runbooks/postgres-replicas-down.md` — both replicas offline
- `docs/runbooks/postgres-rebuild-replica.md` — rebuilding a replica from scratch via `pg_basebackup`
- `docs/runbooks/etcd-watch-investigation.md` — debugging slow watch propagation
- `docs/runbooks/patroni-version-upgrade.md` — rolling Patroni upgrade procedure

## Consequences

**Easier:**

- Automated failover with a 15-30 s RTO. The on-call runbook for "Postgres went down" is one paragraph long because the system recovers on its own.
- Zero-downtime major upgrades. `patronictl` performs a rolling replica upgrade and a controlled switchover for the final step. No maintenance window.
- Backups do not load the primary.
- Cluster is symmetric — same provisioning, monitoring, troubleshooting on all three hosts.
- The entire setup is in reproducible infrastructure-as-code: `patroni.yml`, `etcd.conf`, `pgbouncer.ini`, `haproxy.cfg` all in git, not tribal knowledge.
- Sync replication ([ADR-0088](0088-synchronous-replication-postgres.md)) gives RPO = 0 — committed data on at least 3 disks.

**Harder:**

- Five services to operate that the "single primary" setup did not have: three etcds, three Patroni daemons, plus the backup tooling. Each needs healthchecks, alerts, and an occasional "I can't connect" debugging session.
- Cross-continent latency forces tuning. The defaults from the Patroni quickstart do not work; we have to know why we changed them.
- Application has to think about read/write splitting. Writing to the wrong engine produces subtle consistency bugs. Code review rejects any cross-engine transaction.
- Sync replication latency: ~150-200 ms commit time for cross-region writes (acceptable per [ADR-0088](0088-synchronous-replication-postgres.md)).

## Alternatives considered

### Single primary with periodic backups

Cheapest and simplest. The RTO is hours; the RPO is the interval between backups. Inadequate for a system advertised as a booking platform with health data.

### Streaming replication with manual failover

Half the complexity. Operator promotes the replica when paged. Recovery time bounded by operator response. Works for a single-operator team available 24/7; unworkable otherwise. Promoting by hand is error-prone, especially under stress.

### Two Postgres + one etcd-witness

Rejected in favour of the three-peer topology per [ADR-0086](0086-capacity-planning-baseline.md). A witness saves ~$20-40/month in hardware but creates operational asymmetry — the third host cannot serve traffic — which costs a third of the active-active capacity. The trade-off does not pay.

### Managed Postgres (RDS, Cloud SQL, Hostinger Managed PG, Supabase)

The right answer in a commercial context. Matches the availability target for a per-hour fee. Rejected here for the same reason as the rest of the bare-host commitment in [ADR-0031](0031-active-active-application-deployment.md): failover behaviour, replication mode ([ADR-0088](0088-synchronous-replication-postgres.md)), and recovery drills all have to be inspectable and tunable, and a managed instance replaces them with a vendor SLA plus a region topology we do not choose.

### BDR / multi-master Postgres

Postgres does not natively support multi-master writes. Third-party solutions (BDR, Citus) exist; all are heavyweight. Appropriate for systems writing from multiple regions simultaneously; we are not, and Phase B's regional split (per [ADR-0087](0087-multi-region-data-residency.md)) handles the one case where we would be.

### CockroachDB / YugabyteDB

Postgres-compatible distributed databases with native multi-region support. Decision deferred — would be the natural choice if Phase C requires true global multi-master OLTP. Patroni-managed Postgres is the right answer for Phase A/B's single-primary-per-region model.
