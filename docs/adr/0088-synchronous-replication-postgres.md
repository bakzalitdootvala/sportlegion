# 0088. Synchronous replication policy for Postgres — RPO=0 in sport-health domain

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0019](0019-postgres-ha-patroni-etcd.md) commits to Patroni-managed Postgres HA but did not specify the **replication mode** (synchronous vs asynchronous). The decision affects two metrics that are at the centre of operator-facing reliability commitments documented in [docs/quality-targets.md](../quality-targets.md):

- **RPO (Recovery Point Objective)** — how much data is acceptable to lose during a failure. RPO = 0 means *zero* data loss; the system never confirms a write that is not durably persisted on at least one replica.
- **RTO (Recovery Time Objective)** — how long the system can be unavailable. Targets are independent of replication mode but constrained by what Patroni can promote when a primary fails.

Postgres supports three replication modes:

1. **Asynchronous replication.** Primary commits transaction immediately; WAL streams to replicas in background. RPO is the maximum WAL lag (potentially seconds). Lowest write latency. **Default mode** for streaming replication.

2. **Synchronous replication.** Primary waits for at least one (configurable) replica to confirm WAL receipt before acknowledging COMMIT. RPO = 0 (data committed = data on N replicas). Higher write latency by ~1 round-trip-time (RTT) of WAL across the network.

3. **Synchronous_commit modes** — finer-grained control: `local` (just primary fsync), `remote_write` (replica buffered the WAL), `on` (replica fsync'd to disk), `remote_apply` (replica applied to its data files).

For most general-purpose systems, asynchronous replication is the default — the data-loss window of seconds is acceptable for most domain types.

For SportLegion the calculus is different:

- **Sport-health domain.** The platform manages health data: wearables activity (heart rate, HRV, recovery), workout history, contraindications, biometric image attachments per [ADR-0060](0060-multimodal-ai-capabilities.md), `medical_attention_tier` per [ADR-0061](0061-sport-catalog.md). Loss of medical-relevant records can have direct consequences on user safety — a user's cardiac event history that fails to persist after a primary crash could cause a tier-3 booking to be approved when it should have been blocked.
- **Financial domain.** Payment intents, subscription state, refund records — losing these loses real money and violates basic financial integrity expectations.
- **Audit-log domain.** Audit entries record administrative actions, GDPR consent changes, data-erasure events. Losing audit data means losing accountability — a regulatory non-starter for any enterprise deployment.

The sport-health rationale shifts the calculus: **a slightly slower transaction is an acceptable trade for guaranteed durability**.

## Decision

Postgres uses **synchronous replication** with **`synchronous_commit = on`** and **two synchronous standbys** required (`ANY 2 (replica_b, replica_c)`). This means a transaction commits only after at least 2 of the 3 replicas have fsync'd the WAL to disk.

With three peer-class hosts per [ADR-0086](0086-capacity-planning-baseline.md), this configuration tolerates one replica failure without write-availability impact: if Replica B is down, Replicas A (primary) + C still have data; if Replica C is down, A + B still have data. Both replicas down at the same time — writes block (fail-closed); this is the deliberate trade-off (data integrity over availability).

### Concrete Patroni configuration

The Patroni `dcs.yaml` (stored in etcd) sets:

- `synchronous_mode: true` — Patroni manages the synchronous standby list automatically
- `synchronous_node_count: 2` — Patroni keeps two synchronous standbys at all times (out of two available replicas)
- `synchronous_commit: on` — Postgres must wait for replica fsync, not just network buffer
- `maximum_lag_on_failover: 1048576` (1 MB in bytes) — maximum WAL lag tolerated for a node to be promotable

Postgres-side `synchronous_standby_names` is set by Patroni dynamically based on healthy replicas:

```
synchronous_standby_names = 'ANY 2 (host_b_postgres, host_c_postgres)'
```

This means: any 2 of the named replicas must confirm. Both must be live, but doesn't matter which 2 (we only have 2 replicas — so both required when both are healthy).

### What happens when a replica is offline

**Case 1: 1 replica offline, 1 replica online.**

Patroni reduces `synchronous_standby_names` to `ANY 1 (live_replica)`. Writes continue with the single live replica acknowledging. RPO = 0 still (the live replica has every committed write). RTO unaffected.

**Case 2: Both replicas offline.**

Patroni does **not** automatically degrade to async — it would violate the data-integrity policy. Writes block; the primary returns errors on commit attempts. Read-only operation continues against the primary.

This is **intentional**. The policy is "no committed data without at least one peer copy". Operator must restore at least one replica to resume writes. The expected manual response (to be written as `docs/runbooks/postgres-replicas-down.md`) is:

1. Investigate why both replicas are offline (network partition? both failed simultaneously?)
2. If unrecoverable, accept the policy violation and manually issue `ALTER SYSTEM SET synchronous_commit = local; SELECT pg_reload_conf();` to switch to local-only durability
3. Document the incident and downgrade window in the audit log
4. Restore replicas

This is a **conscious decision to fail-closed** — at the cost of write availability — under the rationale that committed health/financial data must be durable.

### Performance impact

Synchronous replication adds approximately **one network RTT** to every committing transaction:

- Within a region (Hosts A and B in same region): RTT ~0.5-2 ms
- Cross-region (Host A in EU, Replica C in APAC): RTT ~150-200 ms
- Worst case (one local replica + one cross-region replica): write latency = max(local_rtt, cross_region_rtt) ≈ 150-200 ms

To mitigate cross-region RTT in the active-active topology of [ADR-0031](0031-active-active-application-deployment.md), the synchronous-standby selection prefers **same-region replicas first** when available. For the three-host MVP, all three hosts are in different regions (one each in EU, US, APAC), so cross-region RTT is unavoidable.

**Acceptable trade-off**: write latency of 150-200 ms for transactional bookings is well within human-perception threshold. Read latency is unaffected (reads come from cached availability or from primary directly, both region-local).

For **batch operations** (admin bulk operations, data migrations, warehouse batches), batching multiple writes into a single transaction amortises the per-commit cost. A 1000-row migration costs one commit (~200 ms total), not 1000 commits (~200 seconds total).

### Failure modes and observability

- **Replica lag ≥ 1 MB** → Patroni alert; replica deemed not promotable
- **Replica lag ≥ 100 MB** → critical alert; investigation runbook
- **Both replicas offline** → write-block alert; on-call response per runbook
- **Cross-region RTT spike > 500 ms** → warning alert; investigate network or routing issue

Metrics exposed (per [ADR-0018](0018-opentelemetry-collector.md) and [docs/quality-targets.md](../quality-targets.md)):

- `pg_stat_replication.write_lsn` per replica (byte distance from primary)
- `pg_stat_replication.replay_lsn` per replica
- `pg_stat_replication.sync_state` (sync / potential / async)
- `pg_replication_slots.confirmed_flush_lsn`
- Write-commit latency (instrumented in application via OpenTelemetry trace span)

### Why two replicas required, not one

If the policy were "at least 1 sync standby", a degraded state with 1 sync standby would still require both primary and that one standby to be alive for writes to proceed. With 2 sync standbys required (as decided), we get a stronger guarantee: data is on **3** copies (primary + 2 sync replicas) at commit time, surviving any single-host failure with zero data loss.

This aligns with the "RPO = 0, three-copy durability" target articulated in [docs/quality-targets.md](../quality-targets.md).

### Backups under sync replication

Backups (WAL-G or pgBackRest per [ADR-0019](0019-postgres-ha-patroni-etcd.md)) run on a non-primary node to avoid loading the primary with backup I/O. Synchronous replication does **not** affect backup integrity — replicas are bit-for-bit identical to primary at any sync-acknowledged moment.

Point-in-time recovery (PITR) retains the same semantics: WAL archive provides per-second recovery points; restore proceeds normally.

## Consequences

**Easier:**

- **RPO = 0 is provable.** A committed write is on at least 3 copies; loss of any single copy is recoverable; loss of all 3 simultaneously is a catastrophic event handled by off-site backup recovery, not by acceptable data loss.
- **Audit-log durability is automatic.** The same policy that protects bookings protects audit. Compliance posture for [ADR-0021](0021-compliance-posture.md) is materially stronger.
- **The durability contract is written down, not implied.** "RPO = 0 via synchronous replication, fail-closed on multi-replica loss" is an explicit, testable policy; without it, durability is whatever the default replication mode happens to give on the day of the incident.
- **Health and financial data get a matching posture.** Booking, payment, and medical-attention records inherit the same commit guarantee — no per-table reasoning about which writes are allowed to disappear.

**Harder:**

- **Higher write latency.** Cross-region RTT (~150-200 ms) on every committed transaction. Mitigated by intelligent transaction batching in application layers and by the fact that user-facing operations rarely require sub-100 ms commit latency.
- **Dual-replica-failure causes write-block.** Operationally serious — requires runbook response. Mitigated by the rarity of both replicas failing simultaneously (and by chaos drills validating the runbook).
- **Cannot tolerate flaky network easily.** Synchronous replication amplifies network instability — if the network between primary and replica drops 1% of packets, write latency p95 spikes. Requires careful network monitoring and alert thresholds.
- **Cannot use cheaper async-only Postgres-as-a-service offerings.** All managed Postgres providers offer sync replication, but the latency profile depends on their cross-AZ networking quality. For self-hosted setups, this is fine; for managed (deferred per [ADR-0031](0031-active-active-application-deployment.md)), provider choice constrained.
- **Replication slots fill faster** if a replica falls behind under high write load. Mitigated by `wal_keep_size` tuning and aggressive replica recovery procedures.

## Alternatives considered

### Asynchronous replication (default)

Each write commits immediately on primary; WAL streams to replicas asynchronously with seconds of lag. Decision rejected because:

- RPO = seconds (potentially minutes during heavy load) — unacceptable for health/financial data
- During failover, the new primary may be missing recent committed transactions — surprise data loss
- Loss-of-truth in audit log is a compliance non-starter

For non-health-critical SaaS, async is the right default. For SportLegion, it is wrong.

### `synchronous_commit = remote_write` (instead of `on`)

`remote_write` waits for the replica to *receive* the WAL into its OS buffer, but not yet fsync it to disk. Write latency lower (~half of `on` mode), but a power loss on the replica between buffer-receive and disk-fsync loses the data. Decision rejected — given health-domain stakes, full disk durability is required.

### `synchronous_commit = remote_apply`

Stronger than `on` — replica must have *applied* the WAL to its data files (i.e. the data is queryable on the replica) before commit acknowledged. Higher latency than `on` mode by another small increment. Decision rejected — `on` provides durability guarantee equivalent to `remote_apply` for failure-recovery purposes (replica has data on disk; if it crashes, on restart it will apply the WAL it has). The additional latency of `remote_apply` is unwarranted.

### Single sync standby

Require only one synchronous standby (`ANY 1 (replica_b, replica_c)`). Decision rejected because:

- Data is on only 2 copies (primary + 1 standby) at commit time
- Loss of primary + that standby = data loss
- Three-copy durability is the standard for serious health/financial systems

The marginal latency cost of waiting for 2 vs 1 standby is small (the slower of the two RTTs); the durability benefit is substantial.

### Three sync standbys (require all)

`ALL 2 (replica_b, replica_c)` — both replicas must always confirm. Same effect in 2-replica setups as our `ANY 2` decision (since we have exactly 2 replicas). When the cluster scales to 4+ replicas in the future, `ALL` would block on every replica including ones that should be allowed to lag. Decision: `ANY 2` is correct semantics.

### Quorum-based replication (e.g. one-of-two-zones)

Instead of "any 2 replicas", "one replica from each of two zones". Useful when zones map to availability zones in a cloud provider. Decision deferred — relevant when cloud-AZ-aware deployment is adopted (Phase B/C); MVP three-host topology does not have meaningful zone subdivision.

### Logical replication for cross-region

Use Postgres logical replication (instead of streaming) for cross-region replicas. Allows per-table selectivity (e.g. catalog replicates, PII does not). Decision deferred — Phase B/C may use this; MVP uses streaming replication for full WAL coverage as the simpler default.
