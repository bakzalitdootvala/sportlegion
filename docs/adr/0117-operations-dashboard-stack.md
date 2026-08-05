# 0117. Operations dashboard stack — Cockpit (system) + Portainer (Docker) + Grafana (observability)

- **Status:** Proposed
- **Date:** 2026-05-25
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-25 — Proposed (closes the gap on operator-facing UI tooling — answers "what do operators click on instead of cPanel/Plesk?" while staying aligned with our IaC-first posture from [ADR-0112](0112-host-hardening-firewall-docker.md) and zero-trust access model from [ADR-0111](0111-zero-trust-security-posture.md)).

## Context

The platform runs on three peer-class hosts (per [ADR-0086](0086-capacity-planning-baseline.md), [ADR-0103](0103-symmetric-warehouse-distribution.md)) with full stack on each. Day-to-day operational tasks include:

- Inspecting service health on a specific host
- Tailing container logs interactively (beyond what Loki dashboards show)
- Restarting a stuck container without a full Ansible run
- Reviewing per-host CPU / memory / disk / network in real time
- Managing systemd units (Patroni, etcd, Vault, Nginx, HAProxy, keepalived)
- Reviewing journald entries with grep / time-range filtering
- Inspecting Docker networks, volumes, image inventory
- Quick `docker exec` into a container for debugging

These tasks all *can* be done via SSH + CLI. The question is whether **a browser-based dashboard** materially improves operator velocity and reduces error rates without compromising the security posture.

The shared-hosting paradigm (cPanel / Plesk / ISPmanager) is **not the right fit** for this project — those tools are designed for "create new website + email account + WordPress install" workflows that don't apply to an IaC-managed application platform. Adopting one would be a step backward from the Ansible-driven approach in [ADR-0112](0112-host-hardening-firewall-docker.md).

But modern open-source equivalents that **complement** IaC (rather than replace it) do exist. Three complementary tools cover the realistic operational need:

1. **Cockpit** — Red Hat's browser-based system-management UI; single-host scope, mature, lightweight
2. **Portainer Business Edition** — Docker management UI; multi-host scope via Portainer Agents; free forever up to 3 nodes, which is exactly our host count
3. **Grafana** — already in the observability stack per [ADR-0018](0018-opentelemetry-collector.md), [ADR-0110](0110-log-storage-loki-clickhouse.md); covers metrics + logs + traces

Each addresses a different operational layer. Together they form a coherent dashboard story without overlap.

## Decision

**The platform's operations dashboard stack is Cockpit (system-level per host) + Portainer Business Edition on its free 3-node licence (Docker management cross-host) + Grafana (observability). All three are accessible only via the Tailscale bastion per [ADR-0111](0111-zero-trust-security-posture.md); no dashboard is ever exposed on public WAN. Configuration is templated and applied by the existing Ansible playbook per [ADR-0112](0112-host-hardening-firewall-docker.md). No cPanel-style "everything dashboard" is adopted — the three specialised tools are intentional, each for its scope.**

### Layer 1: Cockpit (system-level, per host)

**What it does**: browser-based system-management UI for a single Linux host. Standard tool in Red Hat / Fedora / Debian / Ubuntu repos.

**Capabilities used**:

- Real-time CPU / RAM / disk / network graphs
- systemd unit list + start/stop/restart/status (Patroni, etcd, Vault, Nginx, HAProxy, keepalived, Docker, fail2ban, sshd, etc.)
- journald log viewer with time-range + service-filter + priority filter (graphical `journalctl`)
- Network configuration view (WireGuard interface visible)
- Storage view (RAID 1 status from mdadm — see [ADR-0091](0091-disk-reliability-raid1.md))
- User account management (operator user; SSH keys)
- SELinux status (the `cockpit-selinux` module)
- Software updates view (apt / dnf inventory; we apply via Ansible — Cockpit is read-only here)
- Terminal embedded in browser (when SSH-via-WireGuard convenient)

**Deployment**:

- One Cockpit instance per host: `apt install cockpit cockpit-machines cockpit-storaged` — deliberately **without** any container module. `cockpit-podman` manages Podman and cannot see Docker containers at all; `cockpit-docker` was deprecated and dropped back in Cockpit 215. Docker is Portainer's job, end of story
- Listens on `:9090` bound to **WireGuard interface only** per [ADR-0112](0112-host-hardening-firewall-docker.md) discipline
- TLS terminated by Cockpit itself (uses host's existing cert); operator browser pins via Tailscale routing
- Authentication: PAM-based (system user + SSH key). Tailscale contributes **reachability** to the bastion path, not identity — it is not an identity provider and asserts nothing to Cockpit
- Read-only by default for non-operator roles; full control only for `operator` user
- **NOT** federated across hosts — operator opens 3 tabs (one per host) when needed

**What we don't enable**:

- Cockpit's "Software updates" auto-apply (we apply via Ansible)
- Cockpit's "Add machine" / multi-host federation (Portainer covers cross-host)
- Any container module — see the deployment note above; Docker belongs to Portainer
- AppArmor status — Cockpit has **no** AppArmor module (only SELinux), and our Debian/Ubuntu hosts run AppArmor as the default LSM, so the LSM that actually matters here is the one with no dashboard. This ADR therefore adds an **`aa-status` assertion task to the host playbook** ([ADR-0112](0112-host-hardening-firewall-docker.md) owns that playbook; the AppArmor task is introduced here, not there): the playbook fails if AppArmor is not enforcing, and its output is the record. Checked in Ansible, never in a UI

### Layer 2: Portainer Business Edition (Docker management, cross-host)

**What it does**: web UI for managing Docker (and Docker Swarm / Kubernetes if used).

**Business Edition, not Community Edition** — and it costs nothing. Portainer BE is **free forever for deployments of up to 3 nodes**, and we have exactly three hosts. The reason it matters is that two capabilities this ADR leans on are BE-only: the **role model** (custom roles such as operator / reviewer) and **Activity Audit Logging**. Standing on CE would mean claiming controls we would not actually have. The only obligation attached to the free tier is that the licence key must be **re-issued annually** — a recurring calendar item in the ops runbook, not a cost line.

**Capabilities used**:

- **Multi-host inventory**: all 9 services × 3 hosts visible in one UI via Portainer Agent on each host
- Container start / stop / restart / pause / kill from UI
- Real-time `docker logs` streaming with grep + tail
- `docker exec` (interactive shell) into running container
- Container resource usage graphs (CPU / RAM / network / disk I/O per container)
- Image registry: list, pull, scan, delete
- Network inspection (`sportlegion_internal`, `sportlegion_egress` per [ADR-0112](0112-host-hardening-firewall-docker.md))
- Volume management
- docker-compose stack deploy from UI (alternative entry point; primary is Ansible)
- RBAC: operator role full access; reviewer role read-only — **a Business Edition feature**; CE has no custom role definitions
- Activity Audit Logging of every UI action — **also Business Edition**; CE keeps no queryable action log

**Deployment**:

- Portainer **Server** runs on Host A (single instance — single source of truth UI)
- Portainer **Agent** runs on each of 3 hosts as Docker container (lightweight, ~30MB RAM)
- Server connects to Agents via WireGuard internal network (port 9001 on each host, allow-listed in nftables per [ADR-0112](0112-host-hardening-firewall-docker.md))
- Server UI on `:9443` bound to WireGuard interface; accessed via Tailscale bastion
- Authentication: **OIDC against the same upstream identity provider that sits in front of Tailscale — Google Workspace** — plus per-user RBAC. To be explicit, because this is a common mix-up: **Tailscale is not an identity provider.** It *consumes* OIDC from an upstream IdP; it does not issue identity assertions to downstream applications. Tailscale therefore supplies **network reachability** to the Portainer UI, and Google Workspace supplies **identity**. Two separate controls, both required

**Why Portainer over alternatives**:

- **Komodo / Yacht / Dockge**: newer, lighter, but smaller community, less mature RBAC, less battle-tested at multi-host scale
- **CapRover / Coolify / Dokploy**: full PaaS layer (Heroku-like deployment); we don't want that — we use Ansible + CI/CD for deploys
- **Docker Desktop / Lazydocker**: terminal-only or local-only; Portainer is the multi-host browser UI

### Layer 3: Grafana (observability — already deployed)

Existing per [ADR-0018](0018-opentelemetry-collector.md), [ADR-0110](0110-log-storage-loki-clickhouse.md). Provides:

- Metrics dashboards (per-service request rate / latency / error rate; per-host CPU / RAM / disk; PostgreSQL / Redis / RabbitMQ / ClickHouse / ElasticSearch metrics)
- Logs (LogQL queries against Loki)
- Distributed traces (Jaeger via Grafana datasource)
- Alerts (PagerDuty / Slack on threshold breaches)
- Per-tenant analytics dashboards (operator-tenant view of their own data)

**No additional decision needed** — Grafana already covers this layer. This ADR confirms it as the third pillar of the operations dashboard stack.

### Why specialised tools over single "uber-dashboard"

cPanel-style platforms try to do everything. The cost is **shallow capability per concern**. Three specialised tools give:

- **Cockpit** — system view (Red Hat invests heavily; mature)
- **Portainer** — Docker view (commercial product whose free 3-node Business tier gives full capability)
- **Grafana** — observability (industry standard)

Each does one thing well. Operator switches tabs by concern, not by host. Total operational surface ≤ what cPanel would impose, with each tool more capable in its scope.

### Access model — Tailscale bastion only

All three dashboards listen on **WireGuard internal network only** (`10.0.0.X` per host). No public WAN exposure ever.

Operator workflow:

1. Operator brings up **Tailscale** on workstation (MFA validated)
2. Tailscale routes Tailnet IPs to WireGuard internal IPs via subnet router (each host runs Tailscale subnet router for `10.0.0.0/24`)
3. Operator opens browser to `https://10.0.0.1:9090` (Cockpit on Host A) or `https://portainer.internal` (Portainer Server) or `https://grafana.internal`
4. Authentication: Cockpit (PAM); Portainer (OIDC against Google Workspace); Grafana (OIDC against the same provider). Google Workspace is the upstream IdP that Tailscale itself authenticates against — **Tailscale gates reachability, never identity**, since it is not an identity provider and issues nothing downstream
5. Every action audited in respective tool + journald + Loki

No dashboard is *ever* reachable from public internet. nftables ([ADR-0112](0112-host-hardening-firewall-docker.md)) drops attempts on public interface.

### Cost

| Component | Cost |
|---|---|
| Cockpit | Free (apt package) |
| Portainer Business Edition | Free (3-node free licence; key re-issued annually) |
| Grafana | Free (self-hosted; Grafana Cloud Loki free-tier per [ADR-0110](0110-log-storage-loki-clickhouse.md)) |
| Tailscale | Personal plan, $0 — up to 6 users, unlimited user-owned devices (pricing revised 2026-04-08). **Explicitly non-commercial-use-only**, which this deployment is: no production traffic, no revenue, synthetic reference tenant. The move to Starter (~$6/user/mo) or to self-hosted **Headscale** is triggered the moment the platform is operated commercially — not before. |

**Zero incremental monthly cost**. Storage / CPU footprint per host is negligible (<1% additional resources).

### What this stack does NOT do

- **Provision new VPSs** — not in scope; that's Terraform per [ADR-0118](0118-terraform-third-party-iac.md) (where applicable) plus manual Hostinger panel
- **Deploy application code** — that's CI/CD pipeline (GitHub Actions) + Ansible
- **Manage user accounts in the application** — that's `sportlegion_booking` admin
- **Configure Cloudflare WAF rules** — that's Terraform per [ADR-0118](0118-terraform-third-party-iac.md)
- **Manage tenant subscriptions** — that's `sportlegion_payments` admin
- **Replace runbooks** — runbooks remain the source of truth for incident response per [ADR-0099](0099-multi-jurisdiction-breach-response.md); dashboards inform runbook execution

The dashboard stack is **operational visibility + control** — not deployment automation, not user management, not configuration management. Each of those concerns has its own tool (CI/CD, application admin, Terraform, Ansible).

### What this is NOT

- **Not a "click to deploy a new SaaS instance" tool** — we're not multi-tenant in that sense; tenants are operator organisations, provisioned via the booking service admin
- **Not a replacement for SSH** — SSH (via Tailscale bastion) remains the deepest-level access for advanced ops
- **Not a custom-built dashboard** — we use community tools, not write our own

### Operator runbook reference

`docs/runbooks/operations-dashboard-usage.md` (deferred deliverable) covers:

- Cockpit walkthrough per common task (restart Patroni, view systemd logs, check disk health)
- Portainer walkthrough per common task (restart booking service, deploy compose update, view container logs)
- Grafana walkthrough per common task (debug latency spike, find error pattern in logs, trace a slow request end-to-end)
- "Which tool for which problem?" decision matrix

## Consequences

**Easier:**

- **Operator velocity** — common tasks (restart service, check disk, view logs) take seconds via UI vs minutes via SSH+CLI
- **Lower error rate** — UI confirmations + visual feedback prevent typos in destructive commands
- **Shallower onboarding** for ops contributors — browser UI is more discoverable than terminal commands
- **Audit trail** — Portainer activity log + Cockpit journald + Grafana annotations
- **Shared situational picture** — host, container, and metric views look the same to everyone working an incident, instead of each operator reconstructing state from their own shell history

**Harder:**

- **Three tools to maintain** vs zero (raw SSH baseline) — incremental but real
- **Cockpit / Portainer version upgrades** require attention; both have CVEs occasionally — patch via Ansible
- **Tailscale dependency** — if Tailscale account is compromised, dashboard access is compromised; mitigated by MFA + audit + per-device authorisation
- **Operator must avoid using dashboards for changes that should be in IaC** — discipline issue (changes via Ansible/Terraform; dashboards for inspection + emergency)

## Alternatives considered

### cPanel / Plesk / ISPmanager

Decision rejected — designed for shared-hosting workflows (create website / email / WordPress); fundamentally wrong paradigm for IaC-managed application platform. Adopting would also add proprietary licence cost (some are paid) and vendor lock-in.

### Cockpit-only (no Portainer)

Decision rejected — Cockpit has no usable Docker view at all: `cockpit-podman` targets Podman and does not see Docker containers, and `cockpit-docker` was dropped in Cockpit 215. "Cockpit-only" would mean no container UI whatsoever, let alone the cross-host view our 3-host topology needs.

### Portainer-only (no Cockpit)

Decision rejected — Portainer's system-level view (CPU/RAM/disk/network beyond containers) is weaker than Cockpit's; Cockpit's systemd integration is irreplaceable for non-Docker services (Patroni, etcd, Vault when run as systemd units).

### Komodo / Coolify / Dokploy / CapRover

Decision rejected — these are PaaS layers (Heroku-like), not management UIs. We use Ansible + CI/CD for deploys; adopting a PaaS would create overlap and conflict with that posture.

### Build custom dashboard (in-house React app)

Decision rejected — undifferentiated work. Cockpit + Portainer + Grafana already do better than a custom dashboard would, with zero engineering investment.

### Use SaaS dashboards (Datadog, New Relic, NewRelic Browser)

Decision rejected — vendor lock-in, cost, plus they're observability-focused (overlap with Grafana) without system-level / Docker-level coverage that Cockpit + Portainer give.

### Skip browser dashboards entirely (raw SSH only)

Decision rejected — the velocity / error-rate / onboarding benefit of browser UI is real and essentially free. Trade-off favourable.

## See also

- [ADR-0018](0018-opentelemetry-collector.md) — observability backbone
- [ADR-0086](0086-capacity-planning-baseline.md) — 3 peer-class hosts the dashboards span
- [ADR-0089](0089-wireguard-mesh-network.md) — WireGuard interface dashboards bind to
- [ADR-0091](0091-disk-reliability-raid1.md) — RAID 1 status visible via Cockpit
- [ADR-0099](0099-multi-jurisdiction-breach-response.md) — incident-response runbooks dashboards inform
- [ADR-0103](0103-symmetric-warehouse-distribution.md) — symmetric warehouse Portainer manages
- [ADR-0110](0110-log-storage-loki-clickhouse.md) — Loki + Grafana log access
- [ADR-0111](0111-zero-trust-security-posture.md) — bastion-only access model
- [ADR-0112](0112-host-hardening-firewall-docker.md) — nftables allow-list rules for dashboard ports on WireGuard interface
- [ADR-0118](0118-terraform-third-party-iac.md) — Terraform for third-party config (sister concern)
