# 0090. Edge load-balancing topology — Nginx (front) + HAProxy (DB-aware) + keepalived/VIP

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0076](0076-edge-architecture-nginx-sidecar.md) established `Cloudflare → per-service nginx sidecar → Uvicorn workers` as the application-tier edge. That decision covers **HTTPS request routing** to application services. It does **not** cover two related but distinct concerns:

1. **Database connection routing.** With Patroni-managed Postgres HA per [ADR-0019](0019-postgres-ha-patroni-etcd.md), the primary moves between hosts during failover. Application code does not want to know which host is currently primary — it should connect to a stable address that always routes to the current primary. The default solution PgBouncer per [ADR-0072](0072-database-per-service.md) is on each host but does not itself know which other host's Postgres is primary right now.

2. **Load-balancer high availability.** A single nginx instance per service per host is a per-host single point of failure for that service. If nginx crashes on Host A, traffic to Host A's services is rejected; Cloudflare LB shifts to Host B/C eventually, but during the seconds of detection there's a brief outage.

The first concern — Postgres-aware routing — is the canonical use case for **HAProxy** in HA-database deployments. HAProxy can be configured to query Patroni's REST API every few seconds; whichever host responds "I am primary" gets the write traffic, the others get read traffic.

The second concern — making the in-host LB itself HA — is the canonical use case for **keepalived** + a **floating Virtual IP (VIP)**. Two HAProxy instances run, one as master, one as backup; a VIP "floats" between them; if master dies, backup takes over the VIP within seconds.

The decision is the topology that combines these two patterns coherently with the application-tier edge from [ADR-0076](0076-edge-architecture-nginx-sidecar.md).

## Decision

The edge stack is a **two-layer in-host topology** plus **VIP-managed HAProxy HA**, sitting behind Cloudflare:

```
                                    ┌──────────────────────────────┐
                                    │   Cloudflare (DNS, WAF, CDN, │
                                    │  geo-LB, Zero-Trust Access)  │
                                    └──────────────┬───────────────┘
                                                   │ HTTPS
                                                   ▼
        ┌─────────────────────────────────────────────────────────────────┐
        │  Per-host edge stack (replicated on Host A, B, C)              │
        │                                                                 │
        │   Cloudflare-WAN-IP : 443                                       │
        │              │                                                  │
        │              ▼                                                  │
        │   ┌─────────────────────┐                                       │
        │   │  Nginx (HTTPS edge) │  ← TLS termination                    │
        │   │  + Cloudflare IP    │  ← static files, SSL, security        │
        │   │    allowlist        │    headers, real-IP forwarding        │
        │   │  + WAF micro-rules  │                                       │
        │   └──────────┬──────────┘                                       │
        │              │ HTTP (loopback)                                  │
        │              ▼                                                  │
        │   ┌─────────────────────┐                                       │
        │   │  HAProxy            │  ← path-based routing to              │
        │   │  (HA via VIP +      │    8 service Uvicorn pools            │
        │   │   keepalived)       │  ← health-check upstreams             │
        │   └──────────┬──────────┘                                       │
        │              │ HTTP (loopback)                                  │
        │              ▼                                                  │
        │   ┌─────────────────────────────────────────────┐               │
        │   │  Application services (9 services × N       │               │
        │   │  Uvicorn workers each)                       │               │
        │   └─────────────────────────────────────────────┘               │
        │                                                                 │
        │   Separate HAProxy frontend for DB:                             │
        │   App connection at localhost:6432 → PgBouncer → HAProxy at     │
        │   10.0.0.X:5000 (DB front, all hosts) → current Postgres        │
        │   primary (queried via Patroni REST API)                        │
        └─────────────────────────────────────────────────────────────────┘
```

### Why two layers (Nginx in front of HAProxy)?

Nginx and HAProxy overlap heavily in capability. Splitting them by responsibility makes operational sense:

- **Nginx is the HTTPS terminator.** TLS termination, Cloudflare Origin Certificates, security headers, real-IP forwarding, static-file serving (rarely needed but cheap). Nginx is the L7 master here.
- **HAProxy is the load balancer.** Per-route routing to upstream services, health-check intelligence, sticky sessions where needed, slow-start and surge-prevention semantics. HAProxy is L4/L7 dual-mode and excels at LB-specific patterns.

Nginx-only could do this; HAProxy-only could do this. The **separation by concern** is operationally clearer for new contributors and aligns with how mature ops teams structure these layers.

### Nginx — front-end edge

Per [ADR-0076](0076-edge-architecture-nginx-sidecar.md) (which this ADR builds on, not replaces):

- Listens on `0.0.0.0:443` on each host
- Cloudflare Origin Certificate for TLS
- Cloudflare-IP allowlist (`set_real_ip_from`)
- Real-IP propagation via `CF-Connecting-IP`
- Path-based routing to HAProxy backend
- Static file serving (rare; admin assets if any)
- Per-route security headers
- Compression (`gzip`, `brotli`)

Nginx forwards everything to **a single HAProxy backend** on `localhost:80`. From Nginx's perspective, HAProxy is "the application".

### HAProxy — application LB

HAProxy's job: take requests from Nginx and route to the correct application service's Uvicorn worker pool.

Configuration shape:

- `listen` on `localhost:80` — receives from Nginx
- ACLs distinguishing path prefixes: `/v1/bookings`, `/v1/payments/*`, `/v1/notifications/*`, `/v1/search/*`, `/v1/realtime/*`, `/v1/ai/*`, `/v1/hooks/telegram`, `/v1/hooks/{provider}`
- Per-service backend pools, each pointing to that service's Uvicorn worker socket / port
- Health checks on each upstream
- Slow-start on newly-added backends (avoid thundering herd on restarts)
- Connection draining on graceful shutdown
- Stick-tables for rate limiting (cross-checks Cloudflare-edge rate limits at host level)

### HAProxy HA via keepalived/VIP

Each host runs **two HAProxy processes** plus **keepalived**:

- **HAProxy primary** on the host's WireGuard interface address (`10.0.0.X`)
- **HAProxy backup** on a different port on the same host, ready to take over
- **keepalived** manages a **virtual IP** (`10.0.0.10X` for example) that floats between primary and backup HAProxy

If primary HAProxy crashes, keepalived detects within ~1 second (heartbeat interval) and promotes backup to hold the VIP. Nginx routes to the VIP, so the takeover is transparent.

In practice, **a single host's HAProxy** is the single point of failure for the host's traffic. The VIP+keepalived gives intra-host redundancy. Cross-host failover is handled by Cloudflare LB at the global level — if Host A's whole stack is down, Cloudflare routes to Host B/C.

### HAProxy — DB-aware routing for Postgres

Separate HAProxy instances on each host handle the **Patroni primary discovery**:

- Listens on `10.0.0.X:5000` (a "DB front" port)
- Configured backends: each host's local Postgres at `host_a:5432`, `host_b:5432`, `host_c:5432`
- **HTTP health check** against Patroni REST API: `GET http://host_X:8108/primary` returns HTTP 200 if that host is primary, HTTP 503 otherwise
- HAProxy routes write-traffic to the host that returns 200 — i.e. the current primary
- A **second listener** on `10.0.0.X:5001` does the inverse: health-checks `/replica` endpoint, routes read-only traffic to replicas

PgBouncer on each host points to **localhost's HAProxy DB front**:

- App → PgBouncer (on `localhost:6432`) → HAProxy DB front (on `localhost:5000`) → current Postgres primary (wherever it is)
- Read replica path: App → read-pool PgBouncer → HAProxy `:5001` → any current replica

When Patroni promotes a new primary during failover, HAProxy detects the change via the next REST poll (within seconds) and switches routing transparently. Application sees no manual intervention.

This is the **canonical pattern** in Patroni HA documentation and is operationally proven at scale.

### Cross-host symmetry

All three hosts run identical configurations:

- Each has Nginx, HAProxy (app + DB front + backup), keepalived
- Each can serve traffic to any application path
- Each can route DB traffic to whichever host is currently primary
- Cloudflare distributes external traffic across the three by geo-steering and health-check-based weight

This is **active-active** at the LB layer — no "main LB host" exists; failure of any one host does not move LB load to a single survivor.

### Configuration management

LB configurations live in `ops/lb/`:

```
ops/lb/
├── nginx/
│   └── conf.d/
│       ├── default.conf       # main HTTPS server
│       ├── cloudflare-ips.conf  # auto-updated by cron
│       └── security-headers.conf
├── haproxy/
│   ├── haproxy.cfg            # frontend + backend config
│   └── patroni-checks.lua     # custom Patroni REST integration
└── keepalived/
    └── keepalived.conf        # VIP management
```

Configs are version-controlled. Reloads are triggered by `systemd reload` (zero-downtime).

### Observability

Per [ADR-0018](0018-opentelemetry-collector.md) and [docs/quality-targets.md](../quality-targets.md):

- **Nginx**: access logs to Loki, RED metrics from `nginx-prometheus-exporter`
- **HAProxy**: stats socket exposed locally; `haproxy-prometheus-exporter` reads it; backend health, request rates, connection queue depth, response times
- **keepalived**: VIP-state metric; alerts on unexpected state transitions
- **Patroni REST**: response times measured by HAProxy's health-check duration

Dashboards in `ops/grafana/dashboards/edge/`.

### Failure modes

| Failure | What happens |
|---|---|
| Nginx crashes on Host A | systemd restarts within ~5s; Cloudflare LB has health-check fail-over to Hosts B/C in meantime |
| HAProxy primary crashes on Host A | keepalived promotes HAProxy backup, VIP floats; recovery within ~1s |
| Both HAProxies on Host A crash | Cloudflare LB detects Host A unhealthy via health-checks; routes to B/C |
| Postgres primary on Host A fails | Patroni promotes Host B's Postgres; HAProxy DB-front health-checks update routing within seconds; PgBouncer reconnects transparently |
| Patroni REST endpoint unreachable | HAProxy uses last-known good routing; alert fires; investigation runbook |
| Keepalived split-brain (both nodes claim VIP) | etcd-coordinated election prevents this in practice; if observed, manual restart of keepalived restores correct state |

## Consequences

**Easier:**

- **Database failover is invisible to applications.** PgBouncer + HAProxy DB-front handle Patroni primary changes automatically. Application connection strings stay constant.
- **Per-host LB is HA.** keepalived/VIP eliminates the in-host nginx/HAProxy single point of failure. Failure of one HAProxy process recovers in ~1 second.
- **Cross-host HA is layered.** Cloudflare LB on top, keepalived/VIP intra-host, Patroni for DB. Each layer recovers independently from its own failure modes.
- **Clear separation of concerns.** Nginx for HTTPS, HAProxy for LB, keepalived for VIP. Each tool is used for what it's best at.
- **Pattern is industry-standard.** "Nginx + HAProxy + keepalived for Patroni-backed Postgres" is well-documented in Patroni / Stolon / pg_auto_failover ecosystems; new hires recognise it immediately.

**Harder:**

- **More moving parts.** Nginx, HAProxy (×2 per host), keepalived — three additional systemd services per host plus configurations to maintain.
- **Tuning is harder.** Each layer (Nginx, HAProxy, Patroni REST polling) has its own timeouts that must compose correctly. Misconfiguration shows up as cascading failure during an outage.
- **Health-check semantics need care.** Patroni REST API is the source of truth for "who is primary"; if it's slow or returns ambiguous responses, HAProxy may flap routing. Tunable via `inter` (check interval), `rise` / `fall` (consecutive checks before state change).
- **Observability surface multiplies.** Three services to instrument; one dashboard per layer; alert rules for each.
- **Local-dev story complicates.** docker-compose.dev.yaml must include Nginx + HAProxy + keepalived to faithfully reproduce production behaviour. Some shortcuts are acceptable in dev (single nginx, no keepalived), but maintain awareness of the divergence.

## Alternatives considered

### Cloudflare LB only (no in-host LB beyond Nginx)

Use Cloudflare's built-in load balancer to route traffic across all three hosts. Decision rejected because:

- Cloudflare LB doesn't understand Postgres primary discovery
- Per-route routing to specific application services is harder at the Cloudflare level than locally
- Application-level rate limiting and slow-start happen at the edge of each host, not at Cloudflare's edge

Cloudflare LB **is** the global LB — it routes traffic to whichever host(s) are healthy. In-host LB (Nginx + HAProxy) is the routing **within** the host.

### HAProxy-only (no Nginx)

HAProxy can do TLS termination. Decision rejected because:

- Cloudflare Origin Certificate management is more naturally configured in Nginx (per existing operator familiarity)
- Static file serving is Nginx's strength; if needed, separating it from HAProxy is cleaner
- Two-tool separation per concern is operationally clearer

This is a defensible choice — HAProxy-only would work. The Nginx + HAProxy split is a **stylistic** decision aligned with operator preference and traditional ops idiom.

### Nginx-only (no HAProxy)

Nginx can do load balancing. Decision rejected because:

- Nginx LB capabilities for Patroni-style health-checked-multi-backend routing are less rich than HAProxy's
- HAProxy is the canonical LB for Patroni HA setups
- HAProxy stick-tables and ACLs are more powerful for complex routing

### Pgpool-II for Postgres routing

Pgpool-II is an alternative database-level pooler with primary detection. Decision rejected because:

- More complex than PgBouncer + HAProxy combination
- Connection pooling features overlap PgBouncer's
- Less widely used in modern Patroni setups

### Patroni-aware client libraries (skip HAProxy DB front)

Some libraries (e.g. `psycopg3`'s multi-host connection string with `target_session_attrs=read-write`) can discover the primary natively. Decision rejected because:

- Adds complexity to every application's connection string
- Requires every PgBouncer / app to talk to all three Postgres hosts
- HAProxy abstraction is one place to manage routing logic; keeps app config simple

### Service mesh (Istio / Linkerd) for application LB

Decision rejected per [ADR-0081](0081-service-mesh-not-adopted.md). The mesh would replace HAProxy app-front but adds disproportionate operational cost.

### Single LB host instead of per-host LB

Run one LB host that serves all three application hosts. Decision rejected because:

- LB host becomes single point of failure for the entire system
- Adds a network hop for all internal traffic
- Defeats the geographic distribution rationale of three peer hosts
