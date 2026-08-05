# 0091. Disk-level reliability — RAID 1 mirroring on each host

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0086](0086-capacity-planning-baseline.md) commits each host to **400 GB NVMe SSD storage**. SSDs in production have measurable failure rates — Backblaze's 2024 drive-failure report shows annualised failure rates of 0.5-2% for various NVMe models. With three hosts in operation continuously, the probability of at least one disk failure within a year is ~5-10%.

[ADR-0088](0088-synchronous-replication-postgres.md) addresses **inter-host** durability — committed Postgres data is on at least 3 disks across 3 hosts. RPO = 0 in the cross-host failure model.

But what about **single-disk failure within one host**? When the disk on Host A dies:

- Postgres on Host A goes down (data unrecoverable from local disk)
- Patroni promotes a replica (RTO ≤ 30s per [docs/quality-targets.md](../quality-targets.md))
- Host A is removed from the cluster until disk is replaced and Postgres is rebuilt from scratch
- During the rebuild, the cluster runs at 2-of-3 hosts — degraded redundancy
- Restoration involves either physical disk replacement (hours-to-days) or VM rebuild on new disk (minutes-to-hours)

This is a **recoverable** failure but a **costly** one in operational terms. The cluster's redundancy posture degrades for the duration. If a second host's disk fails before the first is rebuilt, **dual-replica-loss** triggers the write-block policy from [ADR-0088](0088-synchronous-replication-postgres.md) — operational impact significant.

The question is whether to add **intra-host disk redundancy** to make a single-disk failure on one host **non-disruptive** to that host.

## Decision

Each of the three peer-class hosts uses **software RAID 1 (mirroring)** across **two NVMe drives** for all data partitions.

**Hardware implication on [ADR-0086](0086-capacity-planning-baseline.md) baseline:** the "400 GB NVMe SSD per host" line item becomes **2 × 400 GB NVMe SSDs in RAID 1**, presenting **400 GB usable capacity** to the OS (50% of raw capacity, by design). Hardware bill-of-materials adjusts accordingly.

### What is RAID 1

RAID 1 (Redundant Array of Independent Disks, level 1) is **disk mirroring**:

- Two physical disks, treated by the OS as a single logical volume
- Every write goes to both disks simultaneously
- Reads can come from either disk (load balanced or read-from-faster-disk depending on RAID controller)
- If one disk fails, the other continues serving with **zero data loss** — the OS does not even notice from a data-availability perspective

The mathematical guarantee: data is on **two physical surfaces** at all times. Single-drive failure leaves exactly one good copy.

### Software RAID via mdadm

The chosen mechanism is **mdadm** — Linux's software RAID implementation. Reasons:

- Kernel-supported, well-understood, decades of production use
- No vendor lock-in (compared to hardware RAID controllers)
- Compatible with NVMe drives natively
- Tooling (`mdadm`, `/proc/mdstat`) is universal across Linux distributions
- Performance overhead is minimal on modern CPUs (single-digit % CPU at heavy I/O)

### Layout per host

Two 400 GB NVMe drives per host, partitioned and assembled as:

- `/boot` (small partition, optional RAID 1)
- Encrypted root + data volume on RAID 1 across both disks
- LVM on top of RAID 1 for partition flexibility (Postgres, ClickHouse, application data, logs each on separate logical volumes)

Specific layouts depend on provider's installation tooling; the principle is **data on RAID 1, never on single-disk**.

### Operations

**Disk failure detection:**

- `/proc/mdstat` shows array health (`[U_]` indicates one disk failed; healthy is `[UU]`)
- `mdadm --monitor` daemon emits events
- Prometheus `node_exporter` reports `node_md_disks` and `node_md_state` metrics
- Alert: any RAID array in degraded state → P2 alert (replace disk soon, but no immediate data risk)

**Disk replacement:**

- Hot-swap if hardware permits (physical-server scenario): pull failed disk, insert new, `mdadm --add /dev/md0 /dev/<new_drive>` rebuilds array
- VPS scenario: provider replaces virtual disk; rebuild via `mdadm --add` after volume reattach
- Rebuild time: ~1-3 hours at modern NVMe speeds for 400 GB; cluster runs degraded during rebuild but data is fully accessible

**No data loss during rebuild:** RAID 1 remaining-disk continues serving reads and writes. Rebuild copies block-by-block from the survivor to the new disk. The window of vulnerability is "second disk fails during rebuild" — which is cluster-disastrous (host loses all local data) but recoverable from cross-host replication per [ADR-0088](0088-synchronous-replication-postgres.md).

### What RAID 1 does *not* protect against

It is critical to be explicit: **RAID 1 is not a backup**.

- **Logical corruption** (rm -rf wrong directory, app bug deletes data, malicious admin) — replicated to both disks instantly. RAID 1 protects against **physical** disk failure only.
- **Whole-host failure** (kernel panic, RAM corruption, network partition, cable cut) — RAID 1 does not help; both disks are on the dead host.
- **Datacentre fire / flood / theft** — both disks gone. Cross-host replication ([ADR-0088](0088-synchronous-replication-postgres.md)) and off-site backups (Phase 20 from [ROADMAP](../ROADMAP.md)) are the answer.
- **Encryption-key loss** — if the data volume is encrypted (which it should be at-rest), losing the encryption key bricks both disks identically.

RAID 1 is **layer 1** of durability. Layered with cross-host replication (layer 2) and off-site backups (layer 3), the system tolerates a wide range of failures.

### Combined durability story

| Layer | Mechanism | Protects against | RPO impact |
|---|---|---|---|
| **Layer 0 — disk** | RAID 1 on each host | Single drive failure | RPO=0; no failover triggered |
| **Layer 1 — host** | Patroni + sync replication ([ADR-0088](0088-synchronous-replication-postgres.md)) | Whole-host failure | RPO=0; Patroni failover ~30s RTO |
| **Layer 2 — region** | Active-active across regions ([ADR-0031](0031-active-active-application-deployment.md)) | Whole-region outage | RPO=0; Cloudflare LB redirects ~60s RTO |
| **Layer 3 — backups** | WAL-G / pgBackRest off-site | Data corruption, accidental deletion, ransomware | RPO=backup-interval (≤5 min); RTO=hours |
| **Layer 4 — cold archive** | Off-cloud copies | Single-cloud disaster, vendor lock-out | RPO=daily; RTO=days |

RAID 1 specifically eliminates the "we lost a host because a single disk died" failure mode from the operational rotation — that mode now resolves automatically without operator intervention beyond eventually replacing the bad disk.

### Performance characteristics

RAID 1 on NVMe SSDs:

- **Reads**: faster than single-disk (read-balanced across both drives)
- **Writes**: same speed as single-disk write (limited by the slower of the two; both accept the write in parallel)
- **CPU overhead**: < 5% even at sustained heavy I/O
- **Latency**: negligible additional latency vs single-disk

For Postgres workloads under [ADR-0088](0088-synchronous-replication-postgres.md) sync-replication policy, RAID 1 does not become a bottleneck. The dominant write latency is cross-host network RTT, not local disk fsync.

## Consequences

**Easier:**

- **Single disk failure becomes operationally invisible.** The host stays up, Postgres continues, no failover, no degraded-cluster state. Operations team replaces the bad disk at convenience.
- **Reduced operational burden during failures.** A disk failure that previously triggered Patroni failover + alert + manual investigation now triggers a quiet "replace this disk" ticket.
- **Improved compound durability.** Layered with sync replication and off-site backups, the system tolerates a much wider failure spectrum without data loss.
- **Modest hardware cost increase.** Two disks instead of one is roughly +50-80% disk cost. At the per-host level, this adds maybe $5-15/month to infrastructure budget. Minimal in context.
- **Industry-standard practice for production-grade hosts.** All major cloud providers' database-tier offerings have built-in disk-level redundancy; RAID 1 is the on-prem equivalent.

**Harder:**

- **50% storage capacity loss.** 800 GB raw becomes 400 GB usable. Capacity planning per [ADR-0086](0086-capacity-planning-baseline.md) is calibrated against the usable capacity.
- **More complex initial provisioning.** Setting up mdadm RAID at OS install time requires the right partitioning workflow. Most provider installation tooling supports this, but it's not the default in some VPS environments.
- **Requires operator vigilance.** A disk failure goes undetected if alerting is not configured — a second disk failure later is then unrecoverable. Alerting on `node_md_state` is mandatory, not nice-to-have.
- **Rebuild time is real.** 1-3 hours during which the cluster's disk-redundancy posture is degraded. Acceptable, but a window where multi-disk loss is unrecoverable from local disk.
- **Hardware compatibility.** RAID 1 across two NVMe drives requires the hardware/VPS to actually present two drives. Some low-tier VPS plans give one virtual drive only. The capacity-planning baseline must specify two-drive plans explicitly.

## Alternatives considered

### No RAID — single disk per host

Cheapest. Decision rejected because:

- Single disk failure brings down the host
- Failover triggered for a recoverable physical issue
- Cluster runs at 2-of-3 hosts during rebuild — degraded redundancy
- Higher-than-necessary operational burden

If hardware budget were extremely constrained (which it isn't given [ADR-0086](0086-capacity-planning-baseline.md) economics), this would be the fallback. Not justified at the project's funding level.

### RAID 0 — striping

Two disks combined for capacity. **No** redundancy — failure of either disk loses all data. Decision rejected outright; offers nothing but capacity at the cost of doubling failure probability.

### RAID 5 — distributed parity (3+ disks)

Distributes data + parity across 3+ disks; tolerates one disk failure. Decision rejected because:

- Requires 3+ disks per host, increasing hardware cost beyond RAID 1
- NVMe SSDs have known wear characteristics from RAID 5's parity-write amplification — more writes per logical write, faster wear
- Rebuild times are longer (must reconstruct from parity)
- Best for HDD-era arrays with capacity-vs-redundancy tradeoffs; less sensible for SSD-era systems

### RAID 10 — striping mirrored pairs (4+ disks)

Combines RAID 1 mirroring with RAID 0 striping. Tolerates multiple disk failures. Decision rejected because:

- Requires 4 disks per host minimum — hardware cost increase
- For our scale (400 GB per host), the extra durability and capacity is unnecessary
- Adds complexity for no operational gain

Worth revisiting if scale demands it (8+ TB per host).

### ZFS mirror (instead of mdadm)

ZFS provides RAID 1 plus snapshots, compression, checksumming, send/receive replication, and other rich features. Decision deferred because:

- Linux + ZFS requires DKMS-built kernel module — more operational surface than kernel-native mdadm
- ZFS has known memory-pressure characteristics (recommends ECC RAM and significant ARC cache); doesn't fit cleanly with our 32 GB RAM budget where Postgres `shared_buffers` already takes 8 GB
- mdadm RAID 1 + Linux LVM provides the redundancy benefit; checksumming is also achievable via Postgres + ext4 + filesystem checksums

ZFS would be revisited if the scale and feature set required it (e.g. native ZFS-replication for warehouse data, snapshot-based backups). Not at the reference deployment's scale.

### Btrfs RAID 1

Btrfs supports RAID 1 natively. Decision rejected because:

- Btrfs's RAID 1 has had stability concerns historically; not as battle-tested as mdadm + ext4
- Less operator familiarity in mainstream Linux ops culture
- The compelling Btrfs features (snapshots, subvolumes) are not core to our needs

### Hardware RAID controller

Enterprise hardware RAID with dedicated controller card. Decision rejected because:

- VPS environments rarely expose hardware RAID controllers
- Vendor lock-in to specific controllers
- Recovery from controller failure is non-trivial
- Software RAID via mdadm is performant enough on modern hardware

For dedicated bare-metal servers (not VPS), hardware RAID **is** an option; this ADR doesn't preclude it for future tier upgrades.

### Cloud-managed durability (e.g. EBS gp3)

Single virtual disk backed by cloud-provider's underlying durable storage. Decision N/A — the deployment is across multiple providers per [ADR-0086](0086-capacity-planning-baseline.md); managed cloud durability per host varies.

For a future single-cloud deployment, EBS gp3 or equivalent with vendor-claimed 99.999% annual durability would be the equivalent answer.

### "Cross-host replication is enough; skip RAID"

The argument: with sync replication, a single-disk failure triggers Patroni failover; cluster recovers; rebuild Host A's disk; resume. Why bother with RAID? Decision rejected because:

- RAID 1 is **cheaper** to operate than the failover-rebuild path (no failover, no replica re-baseline, no degraded-cluster state)
- Hardware cost of RAID 1 is minimal (~$5-15/month per host)
- Layered durability is the standard for serious production systems

The "cross-host is enough" argument is correct from a *data-loss* perspective (RPO=0 either way). It is wrong from an *operational-cost* perspective. RAID 1 is the cheap defence-in-depth.
