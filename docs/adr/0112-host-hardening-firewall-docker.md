# 0112. Host hardening, firewall policy, and Docker port hygiene

- **Status:** Proposed
- **Date:** 2026-05-20
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-20 — Proposed (operationalises the network-layer microsegmentation referenced in [ADR-0111](0111-zero-trust-security-posture.md); makes host hardening, firewall policy, and Docker port discipline explicit baseline requirements rather than implicit ops practice).

## Context

The platform runs on three peer-class VPS hosts (one per region: EU + US + IN). Each host runs **all 9 application services + Postgres + Patroni + etcd + Vault + RabbitMQ + ClickHouse + ElasticSearch + MinIO + Nginx + HAProxy + WireGuard** in Docker containers, federated together via WireGuard mesh per [ADR-0089](0089-wireguard-mesh-network.md) and load-balanced per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md).

Without explicit host hardening, several attack surfaces emerge by default:

- **Docker daemon** publishes container ports on the host's public interface unless explicitly bound otherwise
- **Internal protocols** (Postgres, RabbitMQ, etcd, Vault, ClickHouse) listen on `0.0.0.0` by default — accessible from anywhere routable to the host
- **SSH** listens on the public interface with password authentication enabled by default
- **WireGuard overlay** is encrypted but still flat — any peer can speak to any port on any other peer unless host-firewall-restricted
- **Lateral movement** from a compromised service to all internal infrastructure is trivial without microsegmentation

The zero-trust posture in [ADR-0111](0111-zero-trust-security-posture.md) requires **microsegmentation at the network layer**. This ADR specifies how that is implemented at the host level.

## Decision

**Every host runs a deny-by-default `nftables` firewall, hardened SSH, hardened Docker daemon, and disciplined Docker compose port declarations. The configuration is templated, version-controlled, and applied via Ansible at provisioning + on every config change.**

### nftables baseline policy

`ops/firewall/nftables.conf.j2` (Jinja-templated; rendered per host with the host-specific peer-IP set):

```
table inet sportlegion {
    # ============================================================
    # Sets — populated per host
    # ============================================================
    set wireguard_peers {
        type ipv4_addr
        elements = { 10.0.0.1, 10.0.0.2, 10.0.0.3 }
    }
    set postgres_cluster {
        type ipv4_addr
        elements = { 10.0.0.1, 10.0.0.2, 10.0.0.3 }
    }
    set rabbitmq_cluster {
        type ipv4_addr
        elements = { 10.0.0.1, 10.0.0.2, 10.0.0.3 }
    }
    set etcd_cluster {
        type ipv4_addr
        elements = { 10.0.0.1, 10.0.0.2, 10.0.0.3 }
    }
    set vault_cluster {
        type ipv4_addr
        elements = { 10.0.0.1, 10.0.0.2, 10.0.0.3 }
    }
    set clickhouse_cluster {
        type ipv4_addr
        elements = { 10.0.0.1, 10.0.0.2, 10.0.0.3 }
    }
    set elasticsearch_cluster {
        type ipv4_addr
        elements = { 10.0.0.1, 10.0.0.2, 10.0.0.3 }
    }
    set cloudflare_ipv4 {
        type ipv4_addr
        flags interval
        # Populated from https://www.cloudflare.com/ips-v4/ via cron job
    }
    set admin_bastion_ipv4 {
        type ipv4_addr
        # Tailscale / Teleport bastion source IPs only
    }

    # ============================================================
    # INPUT chain — default DROP
    # ============================================================
    chain input {
        type filter hook input priority filter; policy drop;

        # Loopback — always allow
        iif "lo" accept

        # Established + related
        ct state established,related accept
        ct state invalid drop

        # ICMP rate-limited (v4 + v6)
        ip protocol icmp limit rate 10/second accept
        ip6 nexthdr icmpv6 limit rate 10/second accept

        # ===== Public interface (eth0) =====
        iif "eth0" jump input_public

        # ===== WireGuard overlay (wg0) =====
        iif "wg0" jump input_overlay

        # Anything else — drop with log (rate-limited)
        log prefix "[fw-drop] " level warning limit rate 5/minute
    }

    chain input_public {
        # SSH only from admin bastion
        tcp dport 22 ip saddr @admin_bastion_ipv4 accept

        # HTTPS from Cloudflare only (origin-pinning)
        tcp dport 443 ip saddr @cloudflare_ipv4 accept

        # HTTP only for ACME-challenge (redirect to 443 in Nginx)
        tcp dport 80 ip saddr @cloudflare_ipv4 accept

        # WireGuard handshake from peer IPs only (peers' real public IPs)
        udp dport 51820 ip saddr @wireguard_peers accept

        # Cloudflare IP-list update endpoint allowed (cron)
        # (everything else dropped by default policy)
    }

    chain input_overlay {
        # SSH — sshd binds the WireGuard address only (see §SSH hardening), so the
        # accept rule has to live here. A dport-22 rule in input_public would be
        # dead, and its absence here would lock every host out of the cluster.
        tcp dport 22 ip saddr @wireguard_peers accept

        # Postgres replication — only from cluster members
        tcp dport 5432 ip saddr @postgres_cluster accept

        # Patroni REST API (8108, not upstream 8008 — see port-allocation note)
        tcp dport 8108 ip saddr @postgres_cluster accept

        # PgBouncer — only from same-host app workers (loopback covered above; intra-host via overlay rare)
        tcp dport 6432 ip saddr @postgres_cluster accept

        # etcd — only between etcd members
        tcp dport { 2379, 2380 } ip saddr @etcd_cluster accept

        # Vault Raft — only between Vault members
        tcp dport { 8200, 8201 } ip saddr @vault_cluster accept

        # RabbitMQ — only between cluster members
        tcp dport { 5672, 25672, 4369, 15672 } ip saddr @rabbitmq_cluster accept

        # ClickHouse cluster — only between cluster members
        tcp dport { 9000, 9009, 8123 } ip saddr @clickhouse_cluster accept

        # ClickHouse Keeper — only between cluster members
        tcp dport { 9181, 9444 } ip saddr @clickhouse_cluster accept

        # ElasticSearch cluster — only between cluster members
        tcp dport { 9200, 9300 } ip saddr @elasticsearch_cluster accept

        # MinIO — replication between sites (9100/9101, not upstream 9000/9001)
        tcp dport { 9100, 9101 } ip saddr @wireguard_peers accept

        # Loki — log ingestion / replication
        tcp dport { 3100, 7946, 9095 } ip saddr @wireguard_peers accept

        # OPA bundle distribution
        tcp dport 8181 ip saddr @wireguard_peers accept

        # Inter-service HTTP — Nginx-to-Nginx via overlay (when service-to-service crosses hosts)
        tcp dport { 8001-8009 } ip saddr @wireguard_peers accept

        # Default drop with log
        log prefix "[fw-overlay-drop] " level warning limit rate 5/minute
    }

    # ============================================================
    # FORWARD — drop everything (no host as router by default)
    # ============================================================
    chain forward {
        type filter hook forward priority filter; policy drop;
        # Allow Docker forwarding via custom networks (managed by Docker iptables-equivalent)
        # Explicit rules only when needed
    }

    # ============================================================
    # OUTPUT — by default allow but log unusual destinations
    # ============================================================
    chain output {
        type filter hook output priority filter; policy accept;
        # Egress allowed by default; egress-filtering is future hardening
    }
}
```

### Port allocation

The firewall rules above are the enforcement; this table is the **allocation of record**. Because all nine application services and every infrastructure component share one host, upstream defaults collide, and two components were moved off theirs.

| Port(s) | Component | Exposure | Note |
|---|---|---|---|
| 80, 443 | Nginx | public (Cloudflare-fronted) | only publicly-reachable ports |
| 8001-8009 | the nine application services | loopback | one port per service, [per-host inventory](../per-host-inventory.md) |
| 5432 | Postgres | WireGuard mesh | |
| 6432 | PgBouncer | loopback + mesh | |
| **8108** | **Patroni REST API** | WireGuard mesh | **moved off upstream 8008** — that belongs to `sportlegion_realtime` in the application range |
| 5000, 5001 | HAProxy DB-front (write / read) | loopback | |
| 2379, 2380 | etcd | WireGuard mesh | |
| 8200, 8201 | Vault | WireGuard mesh | |
| 5672, 15672, 25672, 4369 | RabbitMQ (AMQP, management, clustering, epmd) | WireGuard mesh | |
| 9000, 9009, 8123 | ClickHouse (native, interserver, HTTP) | WireGuard mesh | keeps upstream defaults; 9000 is baked into client connection strings |
| 9181, 9444 | ClickHouse Keeper | WireGuard mesh | |
| 9200, 9300 | ElasticSearch (HTTP, transport) | WireGuard mesh | |
| **9100, 9101** | **MinIO (S3 API, console)** | WireGuard mesh | **moved off upstream 9000/9001** — 9000 taken by ClickHouse, 9001 by the Portainer Agent ([ADR-0045](0045-object-storage-minio.md)) |
| 9001 | Portainer Agent | WireGuard mesh | [ADR-0117](0117-operations-dashboard-stack.md) |
| 3100, 7946, 9095 | Loki | WireGuard mesh | |
| 8181 | OPA bundle distribution | WireGuard mesh | |
| 51820/udp | WireGuard | public | |

Adding a component means claiming a row here first. A collision is not a runtime warning — the second process to start gets `EADDRINUSE` and does not come up, which on a Patroni or ClickHouse port means the host is down for that role.

### SSH hardening

`/etc/ssh/sshd_config` overlay (`ops/host/sshd_config.j2`):

```
# Authentication
PasswordAuthentication no
ChallengeResponseAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
PermitRootLogin no
AllowUsers operator
MaxAuthTries 3
LoginGraceTime 30s

# Listen ONLY on WireGuard interface (not public)
ListenAddress 10.0.0.1   # Per-host: 10.0.0.1 / 10.0.0.2 / 10.0.0.3

# Hardened crypto
KexAlgorithms curve25519-sha256@libssh.org,curve25519-sha256
HostKeyAlgorithms ssh-ed25519,rsa-sha2-512
Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com
MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com

# No port forwarding (bastion-only access pattern per ADR-0111)
AllowAgentForwarding no
AllowTcpForwarding no
PermitTunnel no
GatewayPorts no
X11Forwarding no
PrintMotd no

# Rate limit
MaxStartups 3:30:10
MaxSessions 2

# Verbose logging for audit
LogLevel VERBOSE
SyslogFacility AUTH
```

Plus `fail2ban` with `sshd` jail enabled, ban time 24h, find time 10min, max retry 3.

**Operator access pattern**: Tailscale SSH session OR Teleport bastion → reaches host on `10.0.0.X:22` → never `public_ip:22`. Direct SSH from public WAN is impossible (sshd not listening on public interface, plus nftables drops `:22` from non-bastion sources).

### Docker daemon hardening

`/etc/docker/daemon.json`:

```json
{
  "userland-proxy": false,
  "iptables": true,
  "live-restore": true,
  "log-driver": "journald",
  "log-opts": {
    "tag": "{{.Name}}/{{.ID}}"
  },
  "storage-driver": "overlay2",
  "no-new-privileges": true,
  "icc": false,
  "userns-remap": "default",
  "default-ulimits": {
    "nofile": {
      "Hard": 65536,
      "Soft": 65536,
      "Name": "nofile"
    }
  },
  "default-address-pools": [
    {"base": "172.20.0.0/16", "size": 24}
  ]
}
```

Notes:

- `userland-proxy: false` — uses iptables rules instead of `docker-proxy` userspace forwarder. Lower latency, simpler firewall reasoning.
- `icc: false` — inter-container-communication on default bridge disabled. Forces explicit network membership for any container-to-container traffic.
- `userns-remap: default` — container UID 0 maps to host non-root. Container escape ≠ host root.

**`userns-remap` is mutually exclusive with `network_mode: host`.** Docker refuses to start a container that asks for both — the user namespace and the host network namespace cannot be shared at once, and the daemon returns `cannot share the host's network namespace when user namespaces are enabled`. Rule 5 below runs Postgres, RabbitMQ, etcd, Vault and ClickHouse on the host network, so those five are a **declared exception**: they are launched with `userns: host` in their compose service definition, which opts that container out of the remap while leaving it in force everywhere else.

The exception is bounded and deliberate, not an oversight:

- It covers **five infrastructure containers**, not application code. The nine application services — which run partner SDKs, template engines, and parse untrusted input, i.e. the realistic escape surface — stay remapped.
- Those five already run with host-level privileges by nature (raw disk access, WireGuard-bound listeners) and their images are upstream-official, pinned by digest per [ADR-0037](0037-dependency-security-and-sbom.md).
- The remaining hardening still applies to them: `cap_drop: ALL` with an explicit add-list, `no-new-privileges`, read-only root filesystem where the workload permits, and resource limits.

The alternative — moving those five out of Docker into systemd units — is the cleaner long-term answer and is the intended Phase B direction, since they are stateful, host-pinned, and gain little from containerisation. It is not done now because it would fork the deployment model in two.
- `no-new-privileges: true` — globally prevents `setuid` escalation in containers.

### docker-compose discipline

Project-level rules for all `docker-compose.yaml` files:

#### Rule 1: `ports:` only for true public-facing endpoints

```yaml
# ✅ Correct — Nginx must be reachable from public network
nginx:
  ports:
    - "127.0.0.1:443:443"   # bind to localhost; nftables exposes via DNAT
    - "127.0.0.1:80:80"

# ✅ Correct — internal only via expose
postgres:
  expose:
    - "5432"

# ❌ Wrong — exposes Postgres on public interface
postgres:
  ports:
    - "5432:5432"
```

#### Rule 2: `127.0.0.1` binding by default

When `ports:` is necessary, **bind to localhost** explicitly. The host firewall (nftables) then handles public exposure via DNAT or NAT rules. This avoids Docker silently overriding firewall.

#### Rule 3: Custom networks per stack

Define explicit Docker networks per service stack; never use the default `bridge` network for production:

```yaml
networks:
  sportlegion_internal:
    driver: bridge
    internal: true       # cannot reach internet by default
  sportlegion_egress:
    driver: bridge
    # external network for services that legitimately need internet (LLM calls, etc.)

services:
  booking:
    networks:
      - sportlegion_internal
  ai:
    networks:
      - sportlegion_internal
      - sportlegion_egress  # needs to reach Anthropic / OpenAI
```

#### Rule 4: Container security defaults

Every service container declares:

```yaml
booking:
  image: sportlegion-booking:0.1.4
  read_only: true                    # root filesystem read-only
  tmpfs:
    - /tmp                           # writable tmpfs for working state
  security_opt:
    - no-new-privileges:true
  cap_drop:
    - ALL                            # drop all capabilities
  cap_add:
    - NET_BIND_SERVICE               # only what's strictly needed
  user: "10001:10001"                # non-root user
  ulimits:
    nofile:
      soft: 16384
      hard: 16384
  deploy:
    resources:
      limits:
        cpus: "2.0"
        memory: 2G
      reservations:
        cpus: "0.5"
        memory: 512M
```

#### Rule 5: Internal protocols bind to WireGuard interface only

For host-level Postgres / RabbitMQ / etcd / Vault / ClickHouse (when run outside Docker, or when run with `network_mode: host` — which per the Docker-daemon section above also requires `userns: host` on those five services):

- `postgresql.conf`: `listen_addresses = '127.0.0.1, 10.0.0.X'` (per-host WireGuard IP) — **never** `*` or `0.0.0.0`
- RabbitMQ `RABBITMQ_NODE_IP_ADDRESS`: `10.0.0.X`
- etcd `--listen-peer-urls`, `--listen-client-urls`: `https://10.0.0.X:2380`, `https://10.0.0.X:2379` + `https://127.0.0.1:2379`
- Vault `listener "tcp" address = "10.0.0.X:8200"` + `127.0.0.1:8200`
- ClickHouse `<listen_host>10.0.0.X</listen_host>` + `<listen_host>127.0.0.1</listen_host>`

This means **even if firewall fails open**, internal services are not reachable from public WAN.

### Configuration management

All host-level config (nftables, sshd, daemon.json, sysctl) maintained in **`ops/host/`** directory:

```
ops/host/
├── nftables.conf.j2           # Jinja-templated, per-host rendering
├── sshd_config.j2
├── daemon.json.j2             # Docker daemon
├── sysctl.d/
│   └── 99-sportlegion.conf    # kernel hardening (rp_filter, syncookies, etc.)
├── fail2ban/
│   └── jail.local
└── ansible/
    ├── playbook.yml           # apply all of the above
    └── inventory.yml.example  # 3-host inventory template
```

Apply via `ansible-playbook ops/host/ansible/playbook.yml -i ops/host/ansible/inventory.yml` — idempotent, run on every config change.

### Sysctl hardening

`ops/host/sysctl.d/99-sportlegion.conf`:

```
# Network — anti-spoofing
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
net.ipv4.conf.all.accept_source_route = 0
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.all.log_martians = 1

# TCP — SYN flood resistance
net.ipv4.tcp_syncookies = 1
net.ipv4.tcp_max_syn_backlog = 4096
net.ipv4.tcp_synack_retries = 2
net.ipv4.tcp_syn_retries = 5

# Don't forward IP packets (host is not a router)
net.ipv4.ip_forward = 0
# (Docker overrides this for its own networks; OK)

# Kernel — process hardening
kernel.dmesg_restrict = 1
kernel.kptr_restrict = 2
kernel.unprivileged_bpf_disabled = 1
kernel.yama.ptrace_scope = 1
fs.protected_fifos = 2
fs.protected_regular = 2
fs.protected_hardlinks = 1
fs.protected_symlinks = 1

# Core dump — disabled
fs.suid_dumpable = 0
```

### Audit and drift detection

- **Quarterly** manual audit using `lynis audit system` on each host; results filed in `docs/security/audits/YYYY-Qx-host-audit.md`
- **Continuous** drift detection via Ansible dry-run scheduled (`--check`) — alert on any divergence from declared state
- **CIS Benchmark** alignment for Docker — automated check via `docker-bench-security`
- **AIDE** (Advanced Intrusion Detection Environment) baseline of critical files (`/etc/`, `/usr/bin/`, `/usr/sbin/`) — daily diff check

### Operator runbook reference

`docs/runbooks/host-incident-response.md` covers:
- Suspected host compromise → isolate from WireGuard, dump memory, preserve logs
- Suspected container escape → identify affected container, force redeploy from clean image
- Suspected SSH compromise → rotate operator keys, audit `last`, review fail2ban logs

## Consequences

**Easier:**

- **Lateral movement blocked** — compromised service on host A cannot speak to Postgres on host B unless explicitly in policy
- **Public attack surface minimised** — only `:443` exposed to the world (Cloudflare-pinned), `:80` for ACME, `:51820/udp` to known peers
- **SSH attacks impossible from public WAN** — sshd not listening, firewall drops, fail2ban catches anomalies on bastion
- **Container escape ≠ host compromise** — userns-remap + cap_drop + read_only fs limit blast radius
- **Drift visible** — Ansible check + AIDE alert on unexpected changes
- **Reproducible** — new host bootstraps to compliant state in under 10 minutes via Ansible

**Harder:**

- **Operator workflow** requires bastion (Tailscale SSH or Teleport) — not direct ssh — initial habit shift
- **Cloudflare IP list** must be kept current (cron pulls from Cloudflare API daily)
- **Docker compose discipline** is enforced via code review — no auto-lint catches it cleanly
- **Quarterly Lynis audit** is operator time investment — but pays back as audit deliverable
- **Adding a new internal protocol** requires nftables update + Ansible re-run — friction is intentional (forces conscious decision)

## Alternatives considered

### Rely on cloud provider firewall (security groups) instead of host nftables

Decision rejected, but **not** because the provider firewall is absent — Hostinger ships a VPS firewall in hPanel and through its public API, filtering upstream of the instance, and it is used as the outer layer. The reason it cannot replace host nftables is expressiveness: the panel firewall filters on port and source CIDR, while the policy this ADR needs is **per-overlay-peer and per-service** — Postgres reachable only from `@postgres_cluster`, Patroni REST only from the same set, RabbitMQ clustering only between broker nodes. Those sets are WireGuard addresses that the provider's edge never sees, because the mesh traffic arrives as encapsulated UDP on 51820. The two layers stack rather than compete.

### Skip nftables, rely on Docker iptables alone

Decision rejected — Docker manages its own iptables chain for container traffic but does not enforce host-level policy on non-container traffic (SSH, internal protocols outside Docker, WireGuard). Host nftables is required for full coverage.

### Use ufw (Uncomplicated Firewall) instead of nftables

Decision rejected — ufw is a wrapper around iptables/nftables; for the explicit cluster-IP-set logic we need, raw nftables is clearer. ufw shines for simple desktop scenarios.

### Public direct SSH with key-only auth + fail2ban (skip bastion)

Decision rejected by [ADR-0111](0111-zero-trust-security-posture.md). Bastion + MFA + session recording is the zero-trust posture; key-only-with-fail2ban is yesterday's standard.

### CIS-benchmark-as-a-vendor (Tenable, Qualys, etc.)

Considered for production-grade compliance ops. At this deployment's scale, manual quarterly Lynis + automated AIDE + ansible-check runs the same checks at zero cost and without a vendor agent on every host.

## See also

- [ADR-0019](0019-postgres-ha-patroni-etcd.md) — Patroni binds to WireGuard interface (specifies the listen address discipline this ADR codifies)
- [ADR-0072](0072-database-per-service.md) — PgBouncer placement (also bound to WireGuard / loopback)
- [ADR-0076](0076-edge-architecture-nginx-sidecar.md) — Nginx sidecar binds to public `:443`
- [ADR-0077](0077-secrets-management-vault.md) — Vault binds to WireGuard interface
- [ADR-0079](0079-rabbitmq-topology.md) — RabbitMQ clustering and quorum-queue replication across the three cluster members
- [ADR-0080](0080-service-to-service-auth.md) — mTLS between services (the application-layer complement to network-layer microsegmentation here)
- [ADR-0089](0089-wireguard-mesh-network.md) — WireGuard overlay; this ADR adds firewall on top
- [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md) — Nginx + HAProxy edge stack
- [ADR-0091](0091-disk-reliability-raid1.md) — disk-level reliability complements OS-level hardening
- [ADR-0092](0092-search-engine-elasticsearch-primary.md) — ElasticSearch cluster also binds to WireGuard
- [ADR-0103](0103-symmetric-warehouse-distribution.md) — ClickHouse cluster (Keeper + nodes) binds to WireGuard
- [ADR-0111](0111-zero-trust-security-posture.md) — zero-trust posture this ADR operationalises
- [ADR-0113](0113-multi-layer-ddos-protection.md) — DDoS protection layers above this firewall
