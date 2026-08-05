# 0103. Symmetric multi-region warehouse distribution

- **Status:** Proposed
- **Date:** 2026-05-11
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-11 — Proposed (supersedes the "Host C warehouse-flavoured" pattern from earlier capacity planning by spreading warehouse workload symmetrically across all three peer-class hosts).

## Context

[ADR-0086](0086-capacity-planning-baseline.md) originally placed the warehouse workload (ClickHouse + Airflow + Debezium) primarily on **Host C** — the third peer-class host was characterised as "warehouse-flavoured" with the other two hosts running balanced application workload. The rationale was operational simplicity: concentrate the analytical-database footprint on one host and avoid the complexity of a distributed ClickHouse cluster.

When India became the IN region, Host C became the Mumbai (BOM) host. The warehouse-flavoured concentration pattern starts to show stress:

- **Cross-region CDC ingestion latency**: warehouse CDC sources (Postgres logical replication, RabbitMQ event tap) are in EU and US; data has to traverse 120-250ms cross-region links to reach Host C in Mumbai. Acceptable for batch but suboptimal for the daily DAG completion targets in [docs/quality-targets.md](../quality-targets.md).
- **Single point of analytical failure**: if Host C goes down, the entire warehouse layer stops. No analytical reads, no Airflow runs, no dbt builds, no marts available.
- **Asymmetric resource utilisation**: Host C runs hot on storage and compute; Hosts A and B underutilised their capacity for analytics.
- **Architectural purity**: a "peer-class" topology that is not actually peer-class undermines the [ADR-0031](0031-active-active-application-deployment.md) framing.

The decision to make hosts genuinely symmetric is now overdue. ClickHouse natively supports replicated, sharded, distributed tables — the operational complexity is well-understood and well-documented. Airflow's CeleryExecutor with RabbitMQ broker (per [ADR-0085](0085-airflow-data-pipeline-orchestration.md)) is already designed to distribute work across worker nodes.

## Decision

**The warehouse workload is distributed symmetrically across all three peer-class hosts. ClickHouse runs as a replicated cluster (sharded by `tenant_id`, replicated for HA). Airflow CeleryExecutor runs three workers, one per host. Debezium connectors are deployed per source-region. Each host carries equal share of warehouse storage, compute, and orchestration responsibility.**

The "Host C warehouse-flavoured" pattern from [ADR-0086](0086-capacity-planning-baseline.md) is **superseded for warehouse-specific workload distribution**; capacity baseline numbers in [ADR-0086](0086-capacity-planning-baseline.md) remain valid (still 3 peer-class hosts at 8 vCPU / 32 GB / 400 GB NVMe).

### ClickHouse cluster topology

Three ClickHouse nodes, one per host (Host A in EU, Host B in US, Host C in IN):

- **All three nodes** are full-fledged data + query nodes (no dedicated coordinator)
- **Coordination** via embedded **ClickHouse Keeper** (replaces ZooKeeper dependency) — each node runs a Keeper instance, three-node Keeper quorum
- **Distributed table engine** for marts: each fact/dim table is sharded across all three nodes, with replication factor 2 for HA (any one node down, no data loss, queries continue)
- **Sharding key**: `tenant_id` (consistent hash) — keeps a tenant's data co-located on a deterministic shard, simplifying tenant-scoped queries
- **Replication**: standard ReplicatedMergeTree engine; replicas stored on adjacent hosts so single-host failure leaves all data accessible

Resource footprint per node: ~3-5 GB resident set, capped via `max_server_memory_usage` at roughly 25% of host RAM (ClickHouse is C++ and runs no JVM — ClickHouse Keeper is precisely what removes the ZooKeeper JVM from this stack), ~80-150 GB storage allocated; well within [ADR-0086](0086-capacity-planning-baseline.md) per-host budget alongside the existing Postgres + ElasticSearch + RabbitMQ + Vault + application workloads.

### Airflow distributed topology

Airflow per [ADR-0085](0085-airflow-data-pipeline-orchestration.md) already uses CeleryExecutor with RabbitMQ broker. Configured for three-node deployment:

- **Webserver**: runs on Host A (a single instance suffices at the reference deployment's scale; deferred HA via a keepalived VIP if needed)
- **Scheduler**: runs on Host A (single-scheduler is the simpler pattern; multi-scheduler available if needed at scale)
- **Workers**: one Celery worker process per host (3 workers total); tasks distributed via RabbitMQ-backed Celery queue
- **Metadata DB**: standard Postgres — `sportlegion_warehouse_metadata_db`, the canonical name from [ADR-0072](0072-database-per-service.md) — with HA via the existing Patroni cluster

Workers can pull any task; tasks include `executor_pool` hints so heavy compute can target specific host pools if needed (rare; default pool is sufficient).

### Debezium per source region

Debezium connectors run **per source-region**:

- Connector instance on Host A consumes Host A's local Postgres (EU-region tenant data)
- Connector instance on Host B consumes Host B's local Postgres (US-region tenant data)
- Connector instance on Host C consumes Host C's local Postgres (IN-region tenant data)

Each connector runs as **Debezium Server** and publishes to a region-tagged routing key on the RabbitMQ topic exchange — `cdc.{region}.{schema}.{table}.{op}` per [ADR-0035](0035-analytics-boundary-cdc.md); ClickHouse consumers read from all of them into the unified marts via shard-key routing.

  **There is no Kafka in this platform.** [ADR-0017](0017-rabbitmq-event-bus.md) chose RabbitMQ and rejected Kafka explicitly, with named conditions for revisiting; none has been met. The confusion this sentence used to carry is an easy one and worth naming so it does not recur: ClickHouse's table engine for streaming ingestion is *named* `Kafka`, and per [ADR-0035](0035-analytics-boundary-cdc.md) we point that engine at RabbitMQ's stream plugin, which speaks a close-enough wire protocol. The **engine** is called Kafka; the **broker** is RabbitMQ. Writing "Kafka topic" for what is a RabbitMQ routing key propagated the engine's name into the topology and, from there, into [stack.md](../stack.md) as a component we do not run.

This eliminates the cross-region CDC latency that the Host-C-concentrated model suffered: each source DB's CDC stream is consumed locally by the same-host Debezium connector, with only the *transformed* analytical data crossing region boundaries (smaller, less time-sensitive).

### dbt runs

dbt project executes against the cluster as a single logical warehouse:

- dbt models target the distributed-table layer
- Materialisations: views for staging/intermediate (no storage cost), distributed tables for marts
- Snapshots (SCD Type 2) per [ADR-0083](0083-warehouse-star-schema-scd2.md) operate on distributed tables; consistent across replicas
- Tests run cluster-wide; if any replica reports a different count, alert is raised

### Reverse-ETL distribution

Reverse-ETL DAGs (per [ADR-0085](0085-airflow-data-pipeline-orchestration.md)) push computed metrics back to operational services. With symmetric distribution:

- Airflow worker on the same region as the target operational service runs the reverse-ETL task (latency optimisation)
- Affinity routing via Celery task routing rules

### Storage profile

Each host's NVMe (RAID 1 mirrored per [ADR-0091](0091-disk-reliability-raid1.md)) carries:

- Postgres data — a **full copy**, not a shard: [ADR-0087](0087-multi-region-data-residency.md) keeps a single EU primary in Phase A and defers regional sharding, while [ADR-0088](0088-synchronous-replication-postgres.md) makes the other two hosts full synchronous standbys. Storage must be budgeted for the whole dataset on every host, not a third of it
- ClickHouse data (one-third of the warehouse via sharding, plus replicas of one other shard — the **only** genuinely sharded store here)
- ElasticSearch data — a **full index set** (primary + replica shards across all three nodes per [ADR-0092](0092-search-engine-elasticsearch-primary.md)), again not a third
- RabbitMQ persistent queues (replicated across cluster)
- Vault data (replicated)
- MinIO object storage (replicated)

Storage growth model in `docs/cost-model.md` updated to reflect symmetric distribution.

### Failure modes

- **Single host down (1 of 3)**: ClickHouse cluster operates with reduced replica count; queries continue from remaining 2 hosts. Airflow workers reduce to 2; throughput halves but completion still on-time for typical loads. Debezium for that region pauses (CDC builds backlog); resumes on host recovery, replays from last-committed offset.
- **Two hosts down (2 of 3)**: ClickHouse queries may fail (replicas insufficient for quorum); reads degrade to single-replica reads where available; writes paused. Airflow throughput drops to 1/3; non-critical DAGs paused, critical DAGs continue. Debezium for two regions paused.
- **Network partition**: ClickHouse Keeper requires majority quorum; minority partition becomes read-only; rejoins on heal.

These failure modes are no worse than the Host-C-concentrated model and substantially better for partial-failure scenarios (data still available with one host down).

### Cost-of-distribution evaluation

Symmetric distribution costs nothing extra in raw infrastructure (same 3 hosts, same per-host budget). The added complexity is:

- ClickHouse cluster operation (vs single-node) — well-documented, cluster manages itself with proper Keeper config
- Per-host Debezium config (vs single-host) — connector definitions per region; YAML-driven, 3× the config files but each is small
- dbt against distributed cluster (vs single-node) — fully transparent at SQL level
- Airflow worker pool tuning — one config change to scale to 3 workers

These are setup-cost items, not runtime-cost items. Once configured, day-2 operations are similar to the single-host model.

## Consequences

**Easier:**

- **No single-host warehouse failure** — analytical layer survives single-host outages
- **Cross-region CDC latency eliminated** — each region's CDC consumed locally
- **Symmetric resource utilisation** — three hosts equally loaded; no Host C hot-spot
- **Architectural integrity** — peer-class topology is now actually peer-class
- **Better RTO for analytical workloads** — partial outages don't bring down the whole warehouse

**Harder:**

- **ClickHouse cluster operation complexity** — Keeper quorum, distributed-table semantics, replication monitoring, schema-DDL coordination across replicas. Real but well-understood.
- **More moving parts to monitor** — three Debezium connectors, three ClickHouse nodes, three Airflow workers; observability dashboards multiply but Grafana templates handle this elegantly.
- **dbt run coordination** — historically dbt has been single-warehouse-target; distributed-mode is supported but eval/troubleshoot patterns differ slightly.
- **Schema-change orchestration**: ClickHouse DDL must propagate consistently across replicas; tools like `chproxy` help; `dbt-clickhouse` adapter handles this with proper config.

## Alternatives considered

### Keep Host-C-concentrated warehouse (status quo per ADR-0086)

Decision rejected — see Context. The pattern doesn't survive the move to actual three-region peer-class deployment with India as Host C.

### Two ClickHouse nodes (drop one host as analytical replica)

Decision rejected — three-node ClickHouse Keeper quorum requires three nodes for HA; two-node setup is fragile.

### Move warehouse to dedicated infrastructure (off the application hosts)

Decision rejected — adds infrastructure cost with no justification at this scale; complicates the unified WireGuard mesh; adds network egress costs for CDC streams. Would be the right choice at much larger scale; not at the reference deployment's scale.

### Cloud-managed ClickHouse (ClickHouse Cloud, Altinity Cloud)

Decision rejected — managed service has good operational properties but adds cost and vendor-lock-in. Self-hosted three-node cluster is well within ops capability.

### Multiple ClickHouse clusters per region (federated query)

Decision rejected — federation adds query-routing complexity without clear benefit at the reference deployment's scale. Single distributed cluster is simpler and operationally proven.

## See also

- [ADR-0017](0017-rabbitmq-event-bus.md) — RabbitMQ topology for cross-region event flow
- [ADR-0019](0019-postgres-ha-patroni-etcd.md) — Postgres HA model that inspires ClickHouse topology
- [ADR-0031](0031-active-active-application-deployment.md) — peer-class active-active framing
- [ADR-0035](0035-analytics-boundary-cdc.md) — CDC boundary
- [ADR-0079](0079-rabbitmq-topology.md) — RabbitMQ topology details
- [ADR-0082](0082-warehouse-data-layers.md) — warehouse layer design (no change)
- [ADR-0083](0083-warehouse-star-schema-scd2.md) — star schema (operates on distributed tables now)
- [ADR-0084](0084-dbt-warehouse-transformations.md) — dbt project (targets distributed cluster)
- [ADR-0085](0085-airflow-data-pipeline-orchestration.md) — Airflow distributed topology
- [ADR-0086](0086-capacity-planning-baseline.md) — capacity per-host (numbers unchanged; concentration rule superseded)
- [ADR-0089](0089-wireguard-mesh-network.md) — WireGuard transport for inter-node ClickHouse replication
- [ADR-0091](0091-disk-reliability-raid1.md) — RAID 1 per host
- [ADR-0092](0092-search-engine-elasticsearch-primary.md) — ElasticSearch also distributed across same three nodes
