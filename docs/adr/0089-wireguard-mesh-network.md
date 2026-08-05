# 0089. WireGuard mesh — encrypted overlay network between hosts

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:**
  - 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).
  - 2026-08-05 — Scope split into a **data plane** (classic WireGuard, no control plane) and an **operator-access plane** (Tailscale). The Tailscale rejection applies to the data plane only; see §Two planes.

## Context

[ADR-0086](0086-capacity-planning-baseline.md) commits to **three peer-class hosts in three different regions** (EU, Americas, APAC). [ADR-0019](0019-postgres-ha-patroni-etcd.md), [ADR-0079](0079-rabbitmq-topology.md), [ADR-0077](0077-secrets-management-vault.md), and [ADR-0088](0088-synchronous-replication-postgres.md) all assume that these hosts can communicate with each other:

- **Postgres synchronous replication** — primary streams WAL to two cross-region replicas; commit waits for replica ACK
- **etcd Raft consensus** — Patroni quorum across three nodes
- **Vault Raft consensus** — secret-store consensus across three nodes
- **RabbitMQ clustering** — Erlang distribution and quorum-queue Raft replication between the three nodes of the single stretched cluster ([ADR-0079](0079-rabbitmq-topology.md))
- **MinIO site replication** — object replicas across three hosts
- **Inter-service mTLS** ([ADR-0080](0080-service-to-service-auth.md)) — application-level TLS over the inter-host network

This inter-host traffic carries **all** the platform's most sensitive data: PII, payment intents, audit logs, replication WAL, secrets-related crypto material. The communication channel must be:

1. **Encrypted in transit** — even if the underlying public internet is hostile (it is)
2. **Authenticated** — only the three known hosts can speak the protocol
3. **Topologically sane** — every host can reach every other host directly, without star routing through any single host
4. **Performant** — replication latency sensitivity (sync-replication RTT directly affects write throughput)
5. **Operationally simple** — debugging connectivity at 3 AM during an outage shouldn't require deep VPN-protocol knowledge

The default of "use public internet with mTLS at the application layer" is rejected because:
- Each application protocol (Postgres streaming, etcd Raft, RabbitMQ clustering, Vault Raft, MinIO) has its own TLS implementation; verifying the security posture of all five is a significant audit surface
- Some protocols (etcd Raft) historically had TLS bugs or weak default configurations
- Public-internet endpoints are scanned constantly; even with TLS, exposing Postgres-replication or etcd ports to the internet means defending against constant probe traffic
- Network observability (latency, packet loss) is harder when each application has its own transport

The right answer in 2026 is an **encrypted mesh overlay** — a virtual private network where the three hosts appear to each other as if they were on a private LAN, with all traffic transparently encrypted at the network layer.

## Decision

A **self-hosted classic WireGuard mesh** is deployed on all three hosts, providing a virtual private network on subnet `10.0.0.0/24`. Every host has a tunnel to every other host (full mesh, not hub-and-spoke). Application services bind to the WireGuard interface for inter-host communication.

### Two planes, two mesh technologies

The word "mesh" covers two things here that have different threat models, different membership dynamics, and therefore different answers.

| | **Data plane** | **Operator-access plane** |
|---|---|---|
| Carries | Postgres replication, etcd Raft, Vault Raft, RabbitMQ clustering, ElasticSearch transport, MinIO site replication | A human's laptop reaching a bastion, and from there `10.0.0.X:22` |
| Membership | Three hosts. Fixed. Changes when a host is provisioned — roughly never | Operator devices. Joins and leaves on the timescale of a laptop being replaced or a phone enrolled |
| Consequence of compromise | Total — this is the cluster's internal trust | Bounded by what the bastion and SSH authorise, behind a second factor |
| Technology | **Classic kernel WireGuard**, static peer config | **Tailscale** ([ADR-0112](0112-host-hardening-firewall-docker.md), [ADR-0118](0118-terraform-third-party-iac.md)) |

**The data plane runs classic WireGuard and admits no control plane.** Everything else this ADR specifies — peer keys, PSKs, `/32` AllowedIPs, the `10.0.0.0/24` subnet — is about this plane.

**The operator-access plane runs Tailscale**, with ACLs and device tags managed as code ([ADR-0118](0118-terraform-third-party-iac.md)) and its address range used as the bastion source in the host firewall ([ADR-0112](0112-host-hardening-firewall-docker.md)). This is the dynamic-membership case Tailscale exists for: identity-attached devices, short-lived keys, enrolment and revocation without touching host configuration. Doing it with static WireGuard peers would mean editing three hosts every time an operator device changes — the kind of friction that ends with a long-lived key nobody rotates.

**Why the split is safe rather than a hedge.** Tailscale's coordination server distributes keys and enforces ACLs for operator devices, but it is never in the path of a Postgres write or a Raft vote — the two planes share no keys, no address range and no failure mode. A Tailscale outage costs interactive access, not cluster liveness: the mesh keeps replicating while an operator waits. The converse also holds — a compromised operator device reaches an SSH prompt on a bastion, not the replication network.

The rejection of Tailscale for the *data* plane stands, and is argued under [Alternatives considered](#tailscale-for-the-data-plane).

### Topology

| Host | Public WAN address | WireGuard private address |
|---|---|---|
| Host A (EU) | (provider-assigned) | `10.0.0.1/24` |
| Host B (Americas) | (provider-assigned) | `10.0.0.2/24` |
| Host C (APAC) | (provider-assigned) | `10.0.0.3/24` |

Each host has a **WireGuard interface `wg0`** with two peers (the other two hosts). All three peers form a complete K₃ graph — three vertices, three edges, fully connected.

### Application binding

Application services that need inter-host communication bind to the WireGuard interface address:

- **Postgres** listens on `0.0.0.0:5432` (loopback + WireGuard); `pg_hba.conf` accepts replication connections only from `10.0.0.0/24`
- **etcd** peer-listen on `10.0.0.X:2380`, client-listen on `10.0.0.X:2379`
- **Vault** Raft listen on `10.0.0.X:8201`, client API on `10.0.0.X:8200`
- **RabbitMQ** nodes bind AMQP on `10.0.0.X:5672` and Erlang distribution on `10.0.0.X:25672`; clients use their host-local address, cluster peers use each other's mesh addresses
- **MinIO** site-replication endpoints reference `http://10.0.0.X:9100` (S3 API; see the port-allocation table in [ADR-0112](0112-host-hardening-firewall-docker.md) for why not the upstream default 9000)

Services that are **not** inter-host (Cloudflare-facing edge HTTPS, local PgBouncer-on-host, intra-host loopback connections) bind to public-WAN or loopback as appropriate. **Public WAN ports for Postgres / etcd / Vault Raft / RabbitMQ are not exposed at all** — closed at the firewall.

### Key management

WireGuard uses public-key cryptography per peer. The setup:

- **Per-host private key** generated at provisioning time, stored at `/etc/wireguard/server.key` with `chmod 600`, owned by `root`. Never copied to other hosts.
- **Per-host public key** distributed to other hosts via the deploy pipeline (Vault-managed, but as a configuration artefact rather than runtime secret — see [ADR-0077](0077-secrets-management-vault.md))
- **Pre-shared keys** (PSKs) — additionally configured per-peer-pair as a defence-in-depth layer; gives quantum-resistance hint and protects against compromise of one peer's long-term key
- **Key rotation** — annual rotation cadence; rotation procedure documented as a runbook (rotate one host at a time with a 24-hour overlap window; the new key is added before the old key is removed, ensuring continuous connectivity)

### Routing

WireGuard handles routing internally — packets destined for `10.0.0.0/24` are encapsulated and sent to the appropriate peer's public WAN address. Outside that subnet, normal Linux routing rules apply.

`AllowedIPs` configuration on each peer:

- Host A (EU) `wg0` config — Peer Host B with `AllowedIPs = 10.0.0.2/32`, Peer Host C with `AllowedIPs = 10.0.0.3/32`
- Host B (Americas) — Peer Host A with `AllowedIPs = 10.0.0.1/32`, Peer Host C with `AllowedIPs = 10.0.0.3/32`
- Host C (APAC) — Peer Host A with `AllowedIPs = 10.0.0.1/32`, Peer Host B with `AllowedIPs = 10.0.0.2/32`

`/32` (single-host) routes prevent any peer from inserting routes for arbitrary subnets — defence against a compromised host trying to redirect traffic.

### Performance characteristics

WireGuard is **kernel-mode** (Linux 5.6+) and consistently outperforms userspace VPN alternatives:

- **Throughput**: ~10 Gbps on modern hardware; far above any expected replication need
- **Latency overhead**: ~0.1-0.3 ms — negligible compared to cross-region RTT (50-200 ms)
- **CPU overhead**: minimal — but *not* because of hardware crypto acceleration, and it is worth being exact. WireGuard's data plane is **ChaCha20-Poly1305 only**; it never negotiates AES, so **AES-NI is never used**, and there is no such thing as a ChaCha20 CPU instruction. ChaCha20 is simply **fast in software** — add-rotate-xor over 32-bit words, which vectorises cleanly on SSE2 / AVX2 / NEON. That is precisely why WireGuard chose it, and precisely why it performs well on cheap VPS instances with no crypto accelerator — which is exactly the hardware this deployment runs on

For SportLegion's synchronous-replication latency budget per [ADR-0088](0088-synchronous-replication-postgres.md), WireGuard's overhead is a rounding error. The dominant cost is the cross-region RTT on the public internet; WireGuard adds <1% to that.

### Failure modes and operations

- **Peer disconnect** — WireGuard's `PersistentKeepalive` (set to 25 seconds) keeps connections behind NATs alive. Both ends auto-reconnect on transport failure. No manual intervention.
- **Public IP change** on one host — `Endpoint` in peer config needs updating. Detected by monitoring; updated via deploy pipeline. WireGuard supports `Endpoint = <hostname>:port` with DNS resolution at config-load time, mitigating IP changes if hosts have stable hostnames.
- **Whole-mesh failure** (all three connections down simultaneously) — impossible without all three hosts being unreachable. If detected, the cluster is already in a worse state than network failure; investigate from console-access on hosts.
- **Compromised host** — revoke that peer's public key on the other two hosts; remaining mesh is intact. New host can be onboarded with a fresh key once recovered.

### Monitoring

WireGuard exposes simple metrics (peer count, last-handshake-time per peer, byte counts) via the `wg show` command and the `wireguard_exporter` Prometheus exporter:

- **`wg_peer_last_handshake_seconds`** per peer — alert if > 180s
- **`wg_peer_bytes_sent` / `wg_peer_bytes_received`** — useful for spotting traffic anomalies
- **`wg_peer_handshake_age`** — overall network health indicator

Dashboards in `ops/grafana/dashboards/network/wireguard.json`.

### Bootstrapping

Initial provisioning is **manual** for the first three hosts (a one-time operation per cluster lifetime):

1. Generate per-host keypairs on each host
2. Distribute public keys via the operator's private channel (e.g. encrypted email, signed file in a secure git repo)
3. Configure `wg-quick@wg0.service` on each host with peers
4. Verify connectivity: `ping 10.0.0.1` from Host B should succeed
5. Configure firewall to allow only WireGuard traffic on the WAN port

Once the mesh is up, infrastructure-as-code per [ADR-0086](0086-capacity-planning-baseline.md) onwards manages the rest. Terraform's scope was subsequently settled by [ADR-0118](0118-terraform-third-party-iac.md): it manages third-party services, while VPS provisioning — and therefore adding a new mesh peer — stays manual, because the community VPS provider is too immature to own that path.

### Documentation and runbook

- `docs/runbooks/wireguard-add-peer.md` — adding a fourth host
- `docs/runbooks/wireguard-rotate-keys.md` — annual key rotation
- `docs/runbooks/wireguard-investigate-disconnect.md` — peer-down debugging

## Consequences

**Easier:**

- **Defence in depth.** All inter-host traffic is encrypted at the network layer regardless of what the application protocols do; even if some application TLS is misconfigured, packets on the wire stay encrypted.
- **Single firewall posture.** Public-WAN firewall closes all infrastructure ports (Postgres 5432, etcd 2379/2380, Vault 8200/8201, RabbitMQ 5672/25672/4369). Only Cloudflare-facing public ports (HTTPS 443) and SSH for ops are open. This is a dramatic reduction in attack surface.
- **Network-layer authentication.** A new host trying to join the cluster must have its public key in the existing peers' configs; cannot impersonate.
- **Performance-friendly.** Kernel-mode WireGuard is among the fastest VPN solutions available; latency overhead is negligible for sync-replication budget.
- **Operational simplicity.** WireGuard configuration is small (10-20 lines per host), conceptually clean ("here are my peers, here are their keys"), and well-documented. Compare to OpenVPN's complexity or IPsec's PKI choreography.
- **Industry-standard.** WireGuard is in the Linux kernel since 5.6; no kernel module weirdness. Major cloud providers offer WireGuard-compatible managed services if migration ever desirable.

**Harder:**

- **One more thing to operate.** WireGuard service must be up before Postgres / etcd / Vault start; a startup-ordering bug means cluster comes up disconnected. Mitigated by systemd dependency declarations.
- **Public-IP changes break peer config.** When a provider rotates a host's public IP (rare but happens), the other two peers' WireGuard configs need updating. Mitigated by hostname-based `Endpoint` resolution where supported, monitoring alerts when handshake fails.
- **Key compromise requires rotation.** A leaked private key compromises that peer's identity; full mesh re-key is the response. Annual rotation cadence builds the muscle for this; emergency rotation is the same procedure with urgency.
- **No automatic peer discovery.** All three peers are configured statically. Adding a fourth host requires updating existing configs. Acceptable for our small fixed topology; would be friction at 30-host scale.

## Alternatives considered

### Tailscale for the data plane

[Tailscale](https://tailscale.com) wraps WireGuard with automatic key distribution, NAT traversal, ACL management, and an identity layer. **Rejected for the inter-host data plane** — and only for that plane; see §Two planes above, which adopts it for operator access. Reasons specific to the data plane:

- It puts a third-party coordination server in the trust path of **Postgres replication, etcd Raft, Vault Raft and quorum-queue traffic**. Those are the flows whose compromise is total, and their trust should not depend on a vendor's control plane staying honest and available.
- For a fixed three-host topology the automation is solving a problem we do not have. Three peers, three key pairs, changed roughly never.
- A control-plane outage would be a mesh outage. Classic WireGuard has no control plane to lose — peers are static config and keep working while every external service is down.

### Headscale (self-hosted Tailscale-compatible control plane)

[Headscale](https://github.com/juanfont/headscale) reimplements Tailscale's control plane open-source. Decision rejected because:

- Adds yet another self-hosted service (Headscale itself needs HA)
- For three peers, the management overhead exceeds the saved configuration effort
- Worth revisiting at 10+ peer scale

### Nebula (Slack's WireGuard-derived mesh)

[Nebula](https://github.com/slackhq/nebula) uses a similar tunnelling philosophy but with built-in PKI and lighthouse-mediated discovery. Decision rejected because:

- Smaller community than WireGuard (Linux-kernel-blessed)
- More complex configuration than WireGuard for fixed topologies
- Lighthouse architecture introduces a discovery dependency

Nebula shines at very-large mesh scale; not our case.

### ZeroTier

[ZeroTier](https://zerotier.com) is a managed mesh with similar ergonomics to Tailscale. Decision rejected on the same grounds — managed-third-party dependency, automation we don't need.

### IPsec (e.g. strongSwan)

Industry-standard but operationally complex. Decision rejected because:

- IPsec configuration is notorious for being difficult to debug
- IKE / IPsec PKI is non-trivial
- Performance sometimes inferior to WireGuard

If a future audit requirement specifically demands IPsec (some regulated environments still prefer it), revisit.

### OpenVPN

Veteran VPN solution. Decision rejected because:

- Userspace TUN-mode is significantly slower than kernel-WireGuard
- Larger attack surface (TLS-wrapped tunnel, multiple known historical CVEs)
- Configuration is more verbose

### Public internet with mTLS only at application layer

Already discussed in Context. Rejected for defence-in-depth and audit-surface reasons.

### Cloud provider's private VPC

If all three hosts were in one cloud provider, the provider's private network solves this trivially. Decision N/A — our three hosts are explicitly in different regions / providers per [ADR-0086](0086-capacity-planning-baseline.md).

### Mesh via SSH tunnels

Set up SSH tunnels for each connection. Decision rejected because — operational nightmare at three hosts × multiple ports; SSH not designed as a VPN; performance suboptimal.
