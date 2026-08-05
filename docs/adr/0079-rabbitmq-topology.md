# 0079. RabbitMQ topology — quorum queues, DLX, retry, vhosts

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:**
  - 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).
  - 2026-08-04 — Topology settled as one cluster stretched across the three hosts, with no Federation; publishing moves to a full transactional outbox; queue-leader placement and partition handling made explicit.

## Context

[ADR-0017](0017-rabbitmq-event-bus.md) commits to RabbitMQ as the event bus. [ADR-0078](0078-inter-service-event-taxonomy.md) defines the event taxonomy at the application layer — exchanges, routing keys, payloads. The remaining work is the **broker topology**: HA configuration, queue type choices, dead-letter handling, retry mechanism, permission model, and the cluster shape that aligns with [ADR-0031](0031-active-active-application-deployment.md) active-active deployment.

The active-active topology is the load-bearing constraint: three hosts across three continents, every host serves traffic, RabbitMQ must be available in each region with low cross-region latency. This rules out a single-region broker with cross-region clients (high tail latency, slow failover).

The choices and their failure modes:

1. **Single-node RabbitMQ** — simple, but single point of failure for asynchronous processing across the entire system. Rejected immediately.
2. **Classic mirrored queues across cluster nodes** — the historical HA pattern in RabbitMQ. Has well-known split-brain bugs and requires manual operator intervention after partitions. **Deprecated in RabbitMQ 3.9 (August 2021) and removed outright in 4.0** — on any supported broker version the option no longer exists, so this is not a trade-off we get to make.
3. **Quorum queues** — the modern HA mechanism in RabbitMQ. Raft-based replication with strong consistency, automatic recovery from partitions, no operator intervention. Some throughput penalty vs classic queues but acceptable at SportLegion's scale.
4. **Streams** — RabbitMQ's Kafka-like log feature. Different use case (long-term retention, replay-by-offset). Not the primary need here; revisited if event-sourcing requirements emerge.

For active-active across continents, the cluster question is: **one cluster stretched across all three hosts, or three per-region clusters with Federation between them?**

The obvious objection to one stretched cluster is that cross-continent Raft has unacceptable write latency — Raft needs a majority ack, so a publish waits for the nearest remote host. That objection has two defects.

**First, it assumes a region that does not exist here.** [ADR-0031](0031-active-active-application-deployment.md) does not give us three regions in any meaningful sense — it gives us **three hosts**, one per region. A "three-node cluster inside a region" is therefore three broker processes on one machine. Raft between them protects against a process dying; it does nothing about the machine dying, which takes all three members with it. Such a shape buys a quorum that cannot be reached when it matters, at three times the resource cost.

**Second, the latency objection was aimed at the wrong path.** It is only a user-visible cost if a user request waits for the publish. Under the transactional outbox specified below, it does not: the request commits to Postgres and returns, and a background relay does the publishing. The relay is the only thing that waits for the Raft majority, and it has no user attached.

What settles it is consistency with what the platform already does. **Four of the five distributed components here are already single quorums stretched across the three hosts** — etcd, Vault Raft, ElasticSearch, and Postgres itself, which under [ADR-0088](0088-synchronous-replication-postgres.md) runs `synchronous_commit = on` with `ANY 2` and therefore *already* pays a 150-200 ms cross-continent acknowledgement on every committed transaction. RabbitMQ was the only component not built that way, and the latency it was avoiding is a cost the database pays on every write regardless.

**RabbitMQ's clustering documentation recommends Federation or Shovel over WAN links rather than a stretched cluster**, and notes that three nodes across three availability zones works "if latency is acceptable." That guidance is correct, and it is worth being precise about the assumption underneath it: it assumes **a region contains more than one machine**, so intra-region clustering is available and stretching over a WAN is a risk taken for no gain.

That assumption does not hold here, and not by accident. The deployment shape in [DESIGN §Problem statement](../DESIGN.md) is **three continents, one machine per continent** — the same class of deliberately chosen constraint as three currencies, three privacy regimes and a non-Latin script, and the one with the least off-the-shelf support. Under it the alternatives are not "WAN cluster versus regional cluster". They are **WAN cluster versus no quorum at all**, because a "regional cluster" is three processes on one box and dies with it. Once the real alternatives are named, the guidance stops applying — it was never written about this case — and the risk it warns about becomes something to engineer rather than something to avoid.

That is the problem this ADR is solving, and it is the same problem [ADR-0088](0088-synchronous-replication-postgres.md) already solved for Postgres, [ADR-0077](0077-secrets-management-vault.md) for Vault, and [ADR-0092](0092-search-engine-elasticsearch-primary.md) for ElasticSearch: **make a majority-ack quorum hold over 80-200 ms intercontinental links, and keep that latency off the user's path.** Five quorums, one set of links, one failure domain, one partition rule. §Partition handling below states the mechanisms, and §Consequences states the condition under which the whole premise is wrong.

The other major decisions:

- **Vhosts per service vs single vhost** — vhost is RabbitMQ's tenancy concept. One vhost gives unified visibility but allows any service with broker creds to access any other service's exchanges. Multi-vhost provides hard permission boundaries.
- **Dead-letter handling** — what happens to events that cannot be processed after retries? Drop, dead-letter queue, manual intervention?
- **Retry strategy** — how to retry transient failures without livelocking the broker?

## Decision

### Cluster topology

**One RabbitMQ cluster. Three nodes. One node per host.** Exactly the shape of the etcd, Vault and ElasticSearch clusters alongside it, and for the same reason: the failure the cluster must survive is *the loss of a host*, and the only way to survive that is to have members on the other hosts.

```
   Host A (EU / Frankfurt)     Host B (US)              Host C (IN / Mumbai)
   ┌──────────────────┐        ┌──────────────────┐     ┌──────────────────┐
   │ rabbit@host-a    │◄──────►│ rabbit@host-b    │◄───►│ rabbit@host-c    │
   │ Postgres primary │        │ sync standby     │     │ sync standby     │
   │ etcd · Vault · ES│        │ etcd · Vault · ES│     │ etcd · Vault · ES│
   └──────────────────┘        └──────────────────┘     └──────────────────┘
            └──────── one cluster, quorum = 2 of 3 ─────────────┘
                     all links over the WireGuard mesh (ADR-0089)
```

Every quorum queue has three members, one on each host. A publish is acknowledged once **two of three** have persisted it — in practice the local node plus the nearest remote, so ~80-110 ms from Host A (EU↔US) and ~150-200 ms from Host C. The relay absorbs that, not the user.

**Losing a host is survivable.** Two nodes remain, quorum holds, every queue keeps accepting and delivering. The dead host's node rejoins and catches up from the Raft log when it comes back. Under a per-region shape, losing a host would take that region's entire event bus with it until the machine returned.

There is **no Federation and no Shovel**. One cluster means every node already sees every exchange and every queue; there is nothing to replicate between. That deletes a whole mechanism — federation policies, upstream definitions, per-event-type link configuration, a lag metric, and a runbook — rather than trading it for another.

### Queue leader placement

Each quorum queue elects its own **leader**; followers replicate from it. In a stretched cluster, *where* the leader sits determines the publish latency of that queue, and left alone it lands wherever the cluster happens to put it.

The bad case is concrete. A queue consumed by the EU notifications worker elects its leader on Host C. A publisher on Host A now sends to Frankfurt→Mumbai (~200 ms), and Mumbai then needs one more acknowledgement, nearest being Frankfurt again (~200 ms) — **~400 ms for a queue whose publisher and consumer are both in Europe.** Nothing is broken and nothing alerts; it is simply four times slower than it needs to be, forever, because of where one election landed.

**Policy: `queue-leader-locator = client-local`.** The leader is placed on the node the declaring client is connected to. Since each service connects to its **host-local** broker node ([§Connection management](#connection-management)), a queue declared by the EU instance of notifications gets its leader on Host A, and its publishers — also EU-local — pay the local write plus one nearest-remote ack.

`client-local` is RabbitMQ's default, which is precisely why it must be written down rather than assumed: the alternative `balanced` (leaders spread to even out per-node load) is a reasonable-sounding setting that would silently reintroduce the 400 ms case, and it is exactly the kind of knob an operator turns while tuning something else. It is set in three places for belt-and-braces — the `queue_leader_locator` key in `rabbitmq.conf`, a policy on the `sportlegion` vhost, and `x-queue-leader-locator` on queue declaration in the shared client library.

Leader distribution is a monitored quantity: `rabbitmq_queue_leaders{node}` skewed heavily to one node means either a locator misconfiguration or a host that has been down and never got its leaders back after rejoining (RabbitMQ does not automatically rebalance leaders on rejoin — `rabbitmq-queues rebalance quorum` is an explicit operator action, runbook'd).

### Partition handling

Stretching a cluster over WAN links means the cluster will, eventually, see a partition that is really just a slow link. Three settings decide whether that is an incident or a non-event.

- **`cluster_partition_handling = pause_minority`.** When the cluster splits, nodes that find themselves in the minority **pause themselves** — they stop serving clients until they can see a majority again. This is the setting RabbitMQ recommends for quorum queues, and it is the same bargain Postgres already made: an isolated host cannot commit under `ANY 2` either, so a paused broker on that host is not losing capability the host still had. The alternative `autoheal` picks a winning partition after the fact and discards the losers' state, which is the wrong trade when the queues are already Raft-replicated.
- **`net_ticktime`** governs how quickly a peer is declared unreachable. The default of 60 s puts actual detection between roughly 45 and 75 s. That is deliberately slow, and slow is correct here: a transatlantic link that hiccups for ten seconds should not trigger a cluster-wide leader election. The value is left at the default rather than tightened.
- **RabbitMQ's failure detector is adaptive** — it continuously measures how regularly it hears from each peer and learns the link's normal behaviour, so it accommodates the higher and more variable latency of a WAN without per-link tuning. This is the property that makes a stretched cluster viable at all, and it is why the mitigation list is short rather than elaborate.

**What these three settings do and do not buy.** Together they make a *transient* partition a non-event: detection is slow enough to ride out a hiccup, the minority stops instead of diverging, and the outbox turns a paused local broker into delayed events rather than failed user requests — the relay drains the backlog when the node resumes. What they do not do is make an unreliable link reliable. A genuinely flapping WAN link produces repeated pause/resume cycles, and no broker setting fixes that; `rabbitmq_cluster_partitions` is alerted at any non-zero value precisely so the difference between "exceptional" and "routine" is measured rather than assumed. See §Consequences for what a routine reading means and what it obliges.

### Queue type: quorum queues

All durable queues use **quorum queues**. Reasons:

- **Strong consistency.** A message is acknowledged to the publisher only after Raft majority confirms persistence. No silent message loss during failover.
- **No mirrored-queue split-brain.** Quorum queues use Raft consensus; the failure mode of "two leaders thinking they're correct" is impossible.
- **Memory and disk discipline.** Configurable max-length and overflow behaviour. A runaway producer cannot consume infinite memory.
- **Operator-friendly.** Failover is automatic; no `rabbitmqctl set_policy` rituals after a node loss.

Trade-offs accepted:
- **Lower throughput per queue** than classic queues — irrelevant here. Expected load is **tens of messages per second per host**, derived from the load model in [ADR-0070](0070-inter-service-contracts-openapi.md), which puts internal traffic at "the tens, not thousands" of RPS and rejected gRPC on exactly that basis. The quorum-queue ceiling (10K+ msg/sec per queue) is the *tool's* limit, not our target; we are three orders of magnitude below it
- **Slightly higher disk usage** due to Raft log — acceptable
- **Some features unavailable** — message TTL semantics differ slightly; priority queues not supported (workaround: separate queues for different priorities)

### Vhost layout

**Single shared vhost** `sportlegion` with **per-service-user permissions**.

Why single vhost over per-service vhost:

- Per-service vhost would force per-service exchange/queue duplication for cross-service flows (every service needs a queue in every other service's vhost it consumes from) — operationally heavy
- The permission model from [ADR-0078](0078-inter-service-event-taxonomy.md) (per-service publish allowlists) is enforceable via RabbitMQ's `topic` permission feature within a single vhost
- Broker-wide policies — the leader locator, queue-length limits, DLX bindings — are applied per-vhost. One vhost is one policy set, not nine kept in sync by hand

The vhost has **per-service users** with narrow permissions:

| User | Configure | Write (publish) | Read (consume) |
|---|---|---|---|
| `booking_app` | `^booking\..*` (own queues) | `^booking\.events$\|^user\.events$\|^service\.events$\|^class\.events$\|^wearable\.events$\|^tenant\.events$\|^human\.handoff\.requested$` | `^booking\..*` and `^payment\.events$\|^subscription\.events$\|^wearable\.events$` |
| `payments_app` | `^payments\..*` | `^payment\.events$\|^subscription\.events$` | `^payments\..*` and `^booking\.events$` |
| `notifications_app` | `^notifications\..*` | `^notification\.events$` | `^notifications\..*` and most `*.events` (per [ADR-0078](0078-inter-service-event-taxonomy.md) consumer matrix) |
| `warehouse_app` | `^warehouse\..*` | (none — warehouse is terminal consumer) | `^warehouse\..*` and `*.events` (broad read) |
| `realtime_app` | `^realtime\..*` | (none) | `^realtime\..*` and `^booking\.events$\|^service\.events$\|^class\.events$` |
| `bot_app` | `^bot\..*` | `^interaction\.events$` | `^bot\..*` and `^notification\.events$` (consume user-targeted) |
| `ai_app` | `^ai\..*` | `^ai\.events$\|^corpus\.events$\|^human\.handoff\.requested$` | `^ai\..*` and `^corpus\.events$\|^wearable\.events$` |
| `search_app` | `^search\..*` | (none) | `^search\..*` and `^service\.events$\|^trainer\.events$\|^booking\.events$` |
| `debezium_connector` | `^cdc\..*` | `^cdc\.events$` | (none — publishes only) |

Topic permissions in RabbitMQ enforce these patterns at the broker; a service that violates is rejected with `ACCESS_REFUSED`.

### Dead-letter exchange (DLX) topology

Every queue has a DLX configured. When a message:
- Is rejected (negative ack with `requeue=false`)
- Expires (TTL hit)
- Cannot be delivered (queue length limit)

…it lands in the DLX with original metadata preserved (original exchange, routing key, error reason).

```
queue: booking_events__notifications  (consumed by notifications)
       │
       │ on reject/TTL/length-limit
       ▼
DLX: dlx.notifications
       │
       ▼
queue: dlq.notifications  (operator inspection only, never auto-consumed)
```

Each service has its own DLQ (`dlq.notifications`, `dlq.warehouse`, `dlq.search`, etc.) — failed events of one service do not pollute another's investigation.

Operators can:
- Inspect DLQ contents via Management UI
- Manually republish events to the original queue (after fixing the consumer bug)
- Discard events that are no longer relevant

DLQs are monitored — Prometheus alert when DLQ count > 10 in any 5-minute window. Investigations are runbook'd.

### Retry mechanism with TTL backoff

Transient failures (consumer briefly unable to reach DB, downstream API hiccup) should not immediately go to DLQ. Each consumer queue has companion **retry queues** with TTL-based backoff:

```
main queue: booking_events__notifications
       │
       │ on transient error (nack with requeue=false)
       ▼
retry_5min queue (TTL=300s, dead-letter back to main queue after expiry)
       │
       │ if main queue rejects again
       ▼
retry_1h queue (TTL=3600s)
       │
       │ if main queue rejects again
       ▼
retry_24h queue (TTL=86400s)
       │
       │ if main queue rejects again
       ▼
dlq.notifications (no further retry)
```

Each retry queue dead-letters back to the main queue after TTL expiry — RabbitMQ handles the timing without the consumer needing to schedule.

The consumer code distinguishes:
- **Transient error** → nack, message goes to retry chain. Max 3 retries (5min, 1h, 24h) then DLQ.
- **Permanent error** (poison message, schema violation, business invariant violation) → nack, message goes directly to DLQ. No retry.

The distinction is made by the consumer based on error type. Transient retry is a tax on broker; not used for errors that will not resolve with time.

### Publisher confirms

All publishers use **publisher confirms** (RabbitMQ's broker-level acknowledgment). Publisher gets a confirmation that the message is durably persisted before considering the publish complete.

Without confirms, publishers can have a message "sent" that the broker never received (network drop) or accepted but did not persist (crash window). With confirms, the publisher knows for certain.

The cost: publisher waits for confirm (small latency increase, batched in async clients). The benefit: no silent message loss.

### Publishing pattern: transactional outbox, for every event

**Events are never published from inside a request handler.** The publishing pattern is the full [transactional outbox](https://microservices.io/patterns/data/transactional-outbox.html), applied universally rather than reserved for "important" events:

1. Application opens a transaction
2. Application performs its domain writes **and inserts the event row into that service's `outbox` table — same transaction**
3. Application commits. Either both landed or neither did; there is no third outcome
4. A separate **relay** process polls `outbox` for unpublished rows, publishes them with publisher confirms, and marks them published on confirm

**The order matters, and the inverse order — publish, then commit — is a correctness bug, not a style preference.** Its failure mode is not a lost event, which could be replayed, but a **phantom event**, which cannot be recalled:

> A member books a court in Mumbai. The handler opens a transaction, writes the booking row, publishes `booking.created`, and the broker confirms. The notifications service is already consuming: it renders and sends "your booking is confirmed" to the member's WhatsApp. Then the commit fails — a serialisation conflict against a concurrent booking on the same slot, a disk-full on the primary, a dropped connection to PgBouncer, an application-level rollback three lines later. The transaction rolls back. **There is no booking in the database.** The member arrives with a confirmation on their phone and no reservation.

No retry policy fixes this. The event has already been consumed and acted upon by a downstream service; the platform has made a promise on behalf of a transaction that never happened. Publisher confirms do not help either — they confirm that the *broker* received the message, which is exactly the part that went right.

The reverse order is not merely safer, it is the only order that composes with the rest of this design. Under the synchronous replication of [ADR-0088](0088-synchronous-replication-postgres.md) a commit waits ~150-200 ms for two replicas to fsync — so the publish-then-commit ordering left a **150-200 ms window** in which every event was a potential phantom, and the higher the write latency, the wider the window.

**Cost of doing it properly:**

- **One table per service.** `outbox(id uuid pk, aggregate_type, aggregate_id, routing_key, payload jsonb, created_at, published_at null)`. Indexed on `published_at IS NULL` (partial index) so the relay's poll is a cheap index scan regardless of table size.
- **One relay process per service**, colocated with it. Claims rows with `FOR UPDATE SKIP LOCKED` so all three hosts can run a relay without duplicating work.
- **Delivery is at-least-once, not exactly-once.** The relay can publish and then crash before marking the row published, so the event goes out twice. This is not new — [ADR-0078](0078-inter-service-event-taxonomy.md) already requires idempotent consumers keyed on `event_id`, and that requirement is what makes the duplicate harmless. At-least-once with idempotent consumers is a solved problem; phantom events are not.
- **Added latency is off the user path.** The relay adds its poll interval (250 ms) to end-to-end event delivery. Nothing in the event taxonomy is synchronous with a user request, so this is invisible to the user — unlike the 150-200 ms the previous ordering added *inside* the request.
- **Rows are pruned**, not accumulated: published rows older than 7 days are deleted by an Airflow operational DAG ([ADR-0085](0085-airflow-data-pipeline-orchestration.md)), keeping the table small enough that the partial index stays hot.

Publisher confirms remain in force — but they now protect the **relay's** publish, which is a retryable operation against a durable row, rather than gating a database commit.

### Cross-host event propagation — no mechanism required

The per-region design needed a per-event-type answer to "does this event cross regions?", implemented as selective Federation links: `tenant.events` and `user.events` federated everywhere, `booking.events` kept regional, `cdc.events` shovelled to whichever host ran the warehouse. Each link was one-way, so bidirectional propagation meant two, and the whole apparatus needed its own lag metric and alert threshold.

**With one cluster none of that exists.** Every node sees every exchange and every queue; an event published on Host A is immediately available to a consumer attached to Host C, because they are the same queue. The question "should this event type cross regions?" stops being a configuration decision and becomes a *binding* decision, which is where it belonged all along — a consumer that wants an event binds a queue to the exchange, and that is the entire mechanism ([ADR-0078](0078-inter-service-event-taxonomy.md)).

What replaces federation lag as the thing to watch is **consumer lag**, which we would monitor regardless: `rabbitmq_queue_messages_ready` per queue, alerting on the same 10,000-message depth threshold used elsewhere in this ADR. One metric instead of two, and it measures something a consumer actually experiences.

### Connection management

Each application service uses a **persistent connection pool** to its **host-local** RabbitMQ node:

- Services connect to `10.0.0.X:5672` where `X` is their own host — never to a remote node under normal operation. This is what makes `queue-leader-locator = client-local` place leaders correctly, and it keeps the client-to-broker hop at sub-millisecond latency; the cross-continent cost is paid once, inside the cluster's own replication, not twice
- Failover is to the other two nodes, configured as fallback endpoints in the client. A service whose local node is paused (per §Partition handling) or restarting connects to a remote node and keeps working, at WAN latency, rather than failing
- 1-2 publisher connections per service (multiplexed across many channels)
- 1 consumer connection per service (one channel per consumer)
- Heartbeat = 30s; auto-reconnect on disconnect

Connection-per-channel anti-pattern is forbidden — connections are expensive (TCP + TLS + auth handshake), channels are cheap.

### Capacity per node

One node per host, three nodes total. Per node, and matching the allocation in [ADR-0086](0086-capacity-planning-baseline.md) rather than contradicting it:

- **Memory**: 2-4 GB. Quorum queues hold an in-memory index of enqueued messages plus whatever is in flight. At the load below, a queue at its 10,000-message alarm threshold with 2 KB messages is roughly 20 MB of payload — the budget is dominated by the Erlang VM baseline, not by data
- **Disk**: 20-40 GB. The Raft log is written on all three members and truncated as messages are consumed and checkpointed, so what accumulates is the *unconsumed* set: backlog, the DLQs, and the retry chain. The worst realistic resident case is the 24-hour retry queue fully occupied — order of 10 GB — plus DLQ retention
- **CPU**: a fraction of one core. Cross-continent Raft is dominated by network wait, not computation
- **Throughput expectation**: tens of msg/sec sustained, low hundreds in burst (a batch notification fan-out is the realistic peak). The broker's own 10K+ msg/sec ceiling is headroom, not a target
- **Queue depth alarm**: any queue > 10,000 backlog triggers Slack alert

**Stretching the cluster costs no additional hardware.** Three separate clusters and one stretched cluster contain the same three broker processes; the stretched one replicates each message to all three instead of keeping it in one region, which multiplies the *data* by three — and three times almost nothing is still almost nothing. What changes is latency and failure behaviour, not the bill.

## Consequences

**Easier:**

- **Strong consistency in HA.** Quorum queues eliminate the historical mirrored-queue split-brain bugs. Operator workload is dramatically lower.
- **A host can die.** Two of three nodes keep quorum, every queue keeps accepting and delivering, and the dead node rejoins from the Raft log. This is the property a per-region quorum cannot provide, because such a quorum dies with its host.
- **One cluster to operate, not three.** One set of nodes, one management UI showing the whole system, one upgrade pipeline, one definitions export. Federation policies, upstreams, per-event-type link configuration and a federation-lag alert are all deleted rather than replaced.
- **Cross-host propagation stops being configuration.** Whether an event reaches another host is decided by a queue binding, not by a federation link somebody has to remember to create.
- **Permission model enforced at broker.** A service cannot accidentally publish events outside its allowlist — the broker rejects.
- **DLQ + retry chain for resilience.** Transient failures don't immediately become dead letters; permanent failures are clearly separated for investigation.
- **Publisher confirms eliminate silent loss.** The "did the broker actually receive it?" anxiety is gone.

**Harder:**

- **The cluster's correctness now depends on link quality, and that dependency is the design's load-bearing assumption.** A stretched quorum over intercontinental WAN is the shape the one-machine-per-continent constraint forces, and it holds only while partitions stay exceptional. Four mechanisms carry it — RabbitMQ's adaptive failure detector learning each link's normal behaviour, `net_ticktime` left deliberately slow, `pause_minority` making a split safe rather than divergent, and the outbox keeping majority-ack latency off the user path — and none of them makes a bad link good.

  **The falsification condition, stated so it can be checked rather than argued:** if `rabbitmq_cluster_partitions` is non-zero on a recurring basis — partitions as routine rather than as incidents — the premise has failed. The response is **not** to raise `net_ticktime` until the alarm goes quiet, which converts a visible problem into an invisible one. It is a second machine per region, at which point intra-region clustering with inter-region federation becomes the correct design, the vendor guidance starts applying as written, and the alternative rejected below becomes the decision. The topology is a position with an exit condition, not a preference.
- **Publish acknowledgement is a cross-continent round-trip.** ~80-110 ms from Host A, ~150-200 ms from Host C, because a quorum queue needs two of three members to persist. This is invisible to users only because publishing runs in the outbox relay; anything that publishes synchronously from a request handler would put that latency in front of a user, which is a second, independent reason the outbox is not optional.
- **Leader placement needs a policy and stays needing one.** `client-local` is set in three places, and leaders do not rebalance automatically after a node rejoins — `rabbitmq-queues rebalance quorum` is an operator action with its own runbook. An unnoticed skew is a silent 4× latency penalty on the affected queues.
- **Retry chain queue proliferation.** Every consumer queue spawns 3 retry queues + 1 DLQ = 5 queues per consumer. With nine services and dozens of subscriptions, hundreds of queues exist. Mitigated by infrastructure-as-code declaration; queue creation is automated.
- **Quorum queue throughput ceiling.** ~10K msg/sec per queue — roughly three orders of magnitude above the expected load, so it is not a live constraint. Sharded queues (multiple queues consumed in round-robin) is the scale-out path if that ever changes.
- **Operator literacy required.** Runbooks for: DLQ inspection, replay procedures, partition recovery, quorum-leader rebalance after a node rejoins, cluster expansion. Mandatory documentation in [docs/runbooks/](../runbooks/).

## Alternatives considered

### Three per-region clusters with Federation between them

The case for it: Federation is the canonical RabbitMQ answer for multi-region, it is what the vendor documentation recommends over WAN links, and it keeps every publish at region-local latency.

Why it is rejected:

- **A "region" here is one machine.** Three broker nodes inside a region are three processes on one host. Their Raft quorum dies with the host, so the topology bought no protection against the failure that actually happens, while costing 12 cores and 300 GB per host — on a host with 8 cores and 400 GB total.
- **The latency it protected is not on the user path.** Under the transactional outbox in §Publishing pattern, a user request commits to Postgres and returns; the relay does the publishing. The cross-continent acknowledgement has no user waiting on it.
- **It was inconsistent with every neighbouring component.** etcd, Vault, ElasticSearch and Postgres are all single quorums stretched across the same three hosts over the same links. Postgres in particular pays a 150-200 ms cross-continent acknowledgement on every commit under [ADR-0088](0088-synchronous-replication-postgres.md). Avoiding that cost for the event bus while the database pays it on every write was not a coherent position.
- **It cost a mechanism.** Federation policies, upstreams, per-event-type links, a lag metric, and a runbook — all of which exist only to reconnect what a single cluster never separates.

Federation becomes correct again the moment a region contains more than one host, which is the Phase B/C shape in [ADR-0087](0087-multi-region-data-residency.md): per-region clusters of genuinely multiple machines, federated to each other. That is the documented growth path — **grow a region sideways, then federate**, not "add more nodes to the same box".

### Stretching only some queues across hosts

A hybrid: quorum queues with three members for events that matter, single-member queues pinned to one host for the rest, on the theory that a purely local event does not need a cross-continent acknowledgement. Decision rejected — the operational cost of two queue classes (two failure modes, two monitoring stories, two runbooks, and a per-event-type judgement call at design time) buys back an acknowledgement latency that the outbox relay already absorbs. The saving is real and lands where nobody is waiting.

### Mirrored classic queues instead of quorum

Decision rejected because:
- Deprecated in RabbitMQ 3.9 (2021) and **removed in 4.0** — not merely discouraged but unavailable on every supported version, which makes this less a rejected alternative than a non-option and settles the quorum-queue choice on its own
- Known split-brain failure modes requiring operator intervention
- Quorum queues are the modern answer — and, given the removal above, the only HA queue type left to pick

### One vhost per service

Decision rejected as analysed in the Decision section — operationally heavier than topic permissions in a single vhost, and every broker-wide policy (leader locator, queue limits, DLX) would have to be declared and kept in sync nine times over.

### Use RabbitMQ Streams instead of queues

RabbitMQ Streams (Kafka-like log feature) for some flows. Decision deferred — streams are great for event-sourcing and long-term replay, but SportLegion's primary need is fan-out delivery, where queues are correct. If event-sourcing requirements emerge for warehouse historical replay, streams become an additive layer.

### Polling at consumers (no DLX, no retry queues)

Consumers handle errors entirely in application code with `time.sleep(...)` between retries. Decision rejected because:

- Sleeping consumers occupy queue slots; broker thinks they're processing
- Backoff is fragile; a stuck consumer indefinitely holds messages
- DLX provides operator visibility — a poison message is visible, not silently retried forever
- TTL-based retry queues delegate timing to the broker, which does it well

### Skip publisher confirms for "non-critical" events

Faster but lose delivery guarantee. Decision rejected because the cost of a confirm is low (sub-millisecond) and the failure mode of silent loss is hard to debug — better to have universal confirms.
