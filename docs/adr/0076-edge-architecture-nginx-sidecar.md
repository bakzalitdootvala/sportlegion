# 0076. Edge architecture — Cloudflare → Nginx sidecar → Uvicorn workers

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0031](0031-active-active-application-deployment.md) puts Cloudflare in front of all public endpoints (TLS termination, WAF, DDoS protection, geo-steering, Zero-Trust Access on admin surfaces). The application sits on three bare hosts across three continents, each running the nine services from [ADR-0071](0071-service-decomposition-nine-services.md).

The remaining edge question is what sits **between Cloudflare and each service's Uvicorn workers** on each host. Two layers are needed in practice:

- **Cloudflare-to-host TLS handling**: Cloudflare connects to origins via HTTPS (or via Cloudflare Tunnel). Origins need a valid certificate that Cloudflare trusts, and the origin must verify that incoming traffic actually came from Cloudflare (not a direct internet bypass).
- **Uvicorn process management**: a Python ASGI server like Uvicorn runs as one or more worker processes per service. Something must handle multi-worker management, balancing across them, restart-on-crash, and graceful reload during deploys.

The choices for the in-host layer:

1. **Direct Uvicorn exposure**: Cloudflare connects straight to Uvicorn over HTTPS. Simple, but Uvicorn does not support process management (multi-worker is via `--workers` which is fragile), no per-host rate limiting, no static-file serving (rare in this project, but emergent later), no Cloudflare-bypass protection at the host.
2. **Nginx as a single shared reverse proxy on each host**: one nginx process per host fronting all nine services on that host. Saves resources but creates a single point of failure for the host's edge layer; per-service tuning becomes config-file-management.
3. **Nginx sidecar per service**: each service runs in its own container/unit alongside its own nginx instance. Resource cost is higher; failure domain is per-service; per-service tuning is natural.

Considering the nine-service decomposition with independent deploy cadence and the desire for failure isolation between services, option 3 aligns most naturally with the surrounding decisions. A shared nginx (option 2) re-introduces the kind of cross-service coupling we just spent [ADR-0071](0071-service-decomposition-nine-services.md) and [ADR-0072](0072-database-per-service.md) eliminating.

## Decision

The edge architecture is **Cloudflare → per-service Nginx sidecar → Uvicorn workers**. Each service on each host runs as a unit (container, systemd, etc.) consisting of its own Nginx instance and its own Uvicorn worker pool, communicating over the loopback or a unix socket inside the unit.

### Topology per host

```
Cloudflare (TLS, WAF, geo-steering, rate-limit at edge)
        │
        ▼
+--------------------------------------------------------------+
| Host (bare-metal / VM)                                       |
|                                                              |
|   ┌────────────────────┐  ┌────────────────────┐  ...        |
|   │ booking pod/unit   │  │ payments pod/unit  │             |
|   │  ┌──────────┐      │  │  ┌──────────┐      │             |
|   │  │  Nginx   │      │  │  │  Nginx   │      │             |
|   │  │  :443    │      │  │  │  :443    │      │             |
|   │  └────┬─────┘      │  │  └────┬─────┘      │             |
|   │       │ unix sock  │  │       │ unix sock  │             |
|   │  ┌────▼─────┐      │  │  ┌────▼─────┐      │             |
|   │  │ Uvicorn  │      │  │  │ Uvicorn  │      │             |
|   │  │ workers  │      │  │  │ workers  │      │             |
|   │  └──────────┘      │  │  └──────────┘      │             |
|   └────────────────────┘  └────────────────────┘             |
|                                                              |
+--------------------------------------------------------------+
```

Eight units per host (one per service), each self-contained with its own Nginx + Uvicorn pair.

### Nginx responsibilities per sidecar

1. **TLS termination from Cloudflare.** Each sidecar holds a Cloudflare Origin Certificate (15-year cert issued by Cloudflare's origin CA, trusted only by Cloudflare). Inbound HTTPS terminates here; internal Uvicorn communication is plain HTTP over a unix socket.
2. **Cloudflare-bypass protection.** Nginx allows TCP connections only from published Cloudflare IP ranges (`set_real_ip_from <Cloudflare CIDR>` for every Cloudflare prefix). Direct internet hits the host on port 443, gets connection-refused. Optionally combined with `mTLS via Cloudflare Authenticated Origin Pulls` for cryptographic verification.
3. **Real-IP forwarding.** Nginx extracts the original client IP from the `CF-Connecting-IP` header (set by Cloudflare) and propagates it to Uvicorn via `X-Forwarded-For` and `Forwarded` headers. The application reads the real client IP for audit-log subjects and rate-limit keys.
4. **Per-host rate limiting.** Each sidecar has its own `limit_req_zone` configuration tuned to its service's expected load profile. Booking has higher RPS budgets than the AI service; each sidecar configures appropriately. This is the **second layer** of rate limiting; the first is Cloudflare's edge rate limiting.
5. **Worker-process management for Uvicorn.** Nginx upstream block load-balances across N Uvicorn workers (typically 2 × CPU cores per service). Workers are restarted by systemd or supervisord; nginx detects upstream failures and routes around them.
6. **Passive health checks here; active probing one layer down.** Open-source nginx has **no active health checking** — the `health_check` directive is an NGINX Plus feature, so a claim that nginx "polls `/health/live` periodically" would not survive contact with the binary we actually run. The sidecar therefore uses passive checks on the upstream (`max_fails` / `fail_timeout`): a worker that errors or times out is pulled from the pool for `fail_timeout` and retried afterwards. **Active** probing of `/health/live` is done by **HAProxy** (`option httpchk GET /health/live`), which sits immediately below nginx per [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md) and does this natively at no cost. Nginx's passive checks stay in place as the second line.
7. **Buffering / streaming policy per route.** Most endpoints buffer responses for safety; SSE and WebSocket endpoints (in `sportlegion_realtime`) configure `proxy_buffering off`. AI endpoints that stream LLM tokens configure long `proxy_read_timeout` (60s+) and `proxy_buffering off`.
8. **HTTP/2 inbound** from Cloudflare, **HTTP/1.1** to Uvicorn over unix socket. Uvicorn speaks **HTTP/1.1 only** (plus WebSockets) — it has no HTTP/2 implementation — so HTTP/2 terminates at nginx by necessity rather than preference. On a local unix-socket hop this costs nothing.
9. **Header sanitisation.** Strips internal headers a malicious client might inject (e.g. `X-Forwarded-For` from clients is dropped; only Cloudflare's `CF-Connecting-IP` is trusted).

### Worker count per service

Worker count is tuned per service:

| Service | Default worker count | Rationale |
|---|---|---|
| booking | 2 × CPU cores | High-throughput transactional traffic; CPU-bound on JSON serialisation |
| payments | CPU cores | Lower volume than booking; provider-API I/O bound |
| notifications | 2 × CPU cores | Fan-out heavy; many outbound HTTP calls in parallel |
| search | 2 × CPU cores | Read-heavy, query-bound |
| ai | CPU cores | LLM I/O dominates; few workers needed; high per-request memory |
| bot | 2 × CPU cores | Webhook handling, conversational flows |
| warehouse | 1 worker | Internal-only, scheduled jobs, no concurrency requirement |
| realtime | high (16+) | WebSocket connections are long-lived; many workers needed for connection diversity |

Specific numbers tuned via load-tests per [ADR-0030](0030-load-testing-methodology.md) before production roll-out.

### Per-service Nginx config layout

```
ops/nginx/
├── booking.conf         # booking-specific: rate limits, route timeouts
├── payments.conf        # payments-specific: webhook endpoints, IP allowlists for provider sources
├── notifications.conf
├── search.conf
├── ai.conf              # long timeouts for LLM streaming, no buffering on /v1/ai/chat
├── bot.conf             # webhook endpoints, signature-header pass-through
├── warehouse.conf       # internal-only, restricted IP allowlist
├── realtime.conf        # WebSocket support, no buffering
└── shared/
    ├── tls.conf         # TLS 1.3 only, Cloudflare Origin Cert paths
    ├── cloudflare_ips.conf  # auto-updated via cron from Cloudflare's published list
    ├── security_headers.conf
    └── logging.conf
```

The `cloudflare_ips.conf` file is regenerated daily via a cron job that fetches `https://www.cloudflare.com/ips-v4/` and `https://www.cloudflare.com/ips-v6/`. A deploy that fails to update this file does not break the service — old ranges are valid for months.

### Certificate management

- **Inbound** (Cloudflare → Nginx): Cloudflare Origin Certificate, valid for 15 years, issued via Cloudflare API at provisioning time, stored in Vault per [ADR-0077](0077-secrets-management-vault.md). Mounted into the sidecar at runtime via Vault Agent.
- **Inter-host** (Nginx-to-Nginx mTLS for direct cross-host calls, where applicable per [ADR-0080](0080-service-to-service-auth.md)): self-managed CA via cert-manager or step-ca, certificates rotated automatically every 90 days.

### Logging

Nginx access logs go to `stdout`/`stderr`, captured by the host's log shipper (Vector / Promtail) and forwarded to Loki per [Phase 17 ROADMAP](../ROADMAP.md). Log format includes request ID, real client IP, response time, upstream response time, response size. Per [ADR-0012](0012-log-payload-sanitisation.md), no request bodies are logged at this layer.

### Failure handling

- **Uvicorn worker crashes** → systemd / supervisor restarts the worker; nginx upstream pool drains the dead worker; subsequent requests route to healthy workers
- **Nginx crash** → systemd restarts; brief downtime for that service on that host (seconds); Cloudflare load-balances to other hosts in active-active topology per [ADR-0031](0031-active-active-application-deployment.md)
- **All workers + nginx down on a host** → Cloudflare health-checks fail; geo-steering removes the host from the routing pool; traffic flows to healthy hosts

### Local-dev parity

`ops/docker/compose.dev.yaml` brings up each service with its own nginx sidecar, mounting the same `ops/nginx/{service}.conf` configs as production. Self-signed certificates replace Cloudflare Origin Certs in dev. The dev stack mirrors production topology so configuration bugs surface locally.

## Consequences

**Easier:**

- **Failure isolation per service.** Nginx misconfiguration in one service's sidecar does not affect any other service. Restart of one sidecar does not interrupt others.
- **Per-service tuning is natural.** Long-timeout AI endpoints, no-buffer streaming for realtime, IP-allowlist for warehouse — each service's nginx config is its own concern, not a feature in a shared config that one team has to coordinate with seven others.
- **Cloudflare bypass actually blocked.** Without the IP-allowlist, attackers who learn the host IP (via cert-transparency logs, DNS history, etc.) can hit origin directly and bypass WAF / rate-limit. With per-sidecar IP allowlist, this is closed.
- **Production-grade Uvicorn deployment.** Multi-worker management, graceful restart, **passive** upstream health checking (active probing is HAProxy's job, per the note above) — the mature reverse-proxy capabilities Uvicorn does not natively provide.
- **Observability coherence.** Nginx logs every request with detailed metadata (real IP, response codes, upstream time). Combined with application traces (per [ADR-0018](0018-opentelemetry-collector.md)), gives a complete request lifecycle.

**Harder:**

- **Resource overhead.** One nginx process per service per host = 27 nginx processes across the three-host cluster. Each nginx is small (~10-50 MB RAM idle) but the overhead is non-zero. At the reference deployment's host sizing this is fine; on low-resource VPS hosting it would be a concern.
- **Configuration management.** Eight nginx configs to maintain, with shared partials in `ops/nginx/shared/`. Drift between services is possible if not reviewed. Mitigated by linting (`nginx -t`) in CI and a shared base config.
- **Certificate distribution.** Each sidecar needs the Cloudflare Origin Cert and (for inter-host) its own internal cert. Vault Agent handles distribution but adds operational complexity.
- **Deploy coordination.** A new service requires not just a new application unit but also a new nginx config, a new Cloudflare DNS record, a new Cloudflare-bypass-protection rule. Mitigated by deploy templates and IaC.
- **HTTP/3 (QUIC) support.** HTTP/3 is increasingly important for mobile clients. Cloudflare handles HTTP/3 at edge; Cloudflare-to-origin can be HTTP/2 (or HTTP/1.1). Origin nginx need not support HTTP/3 — clients never see Cloudflare-to-origin protocol — but if Cloudflare ever requires HTTP/3 on origin, nginx upgrade path is needed.

## Alternatives considered

### Direct Uvicorn exposure (no Nginx)

Cloudflare connects straight to Uvicorn over HTTPS. Decision rejected because:

- Uvicorn lacks production-grade multi-worker management; running with `--workers N` re-implements process management poorly compared to a dedicated tool
- No per-host rate-limiting layer; single line of defence at Cloudflare is fragile
- No straightforward Cloudflare-bypass protection — Uvicorn does not have a clean "deny non-Cloudflare IPs" facility comparable to nginx's `geo` and `set_real_ip_from`
- Streaming endpoints (SSE, WebSocket, LLM token streaming) work but lack tuning knobs nginx provides

### Single shared Nginx per host

One nginx process per host, fronting all nine services. Decision rejected because:

- Single point of failure for the host's entire edge layer
- Configuration becomes an interaction matrix — booking config can break payments routing if shared partials misbehave
- Reload of nginx during deploy of one service interrupts all services on the host briefly
- Per-service tuning (timeouts, buffering, rate-limits) becomes config-merge politics

The shared-nginx approach saves ~150 MB of RAM per host. That is worth far less than the failure-isolation and decoupling benefit of sidecars.

### Caddy instead of Nginx

Caddy auto-provisions Let's Encrypt certs and has clean configuration. Decision rejected because:

- Cloudflare Origin Certs are not Let's Encrypt — Caddy's auto-provisioning is irrelevant
- Caddy's config language is less battle-tested in high-load scenarios than nginx
- Operational tooling (logs, metrics, tuning literature) for nginx is overwhelmingly more mature

Caddy is excellent for direct-to-internet deployments without Cloudflare — automatic certificate management is its headline feature, and Cloudflare already owns that here.

### HAProxy instead of Nginx

HAProxy is excellent at TCP load balancing. Decision rejected because:

- HAProxy's HTTP-layer features (header rewriting, body buffering, static-file serving) are weaker than nginx's
- The HAProxy advantage is at L4; the relevant work here is L7
- Smaller community for HTTP-specific tuning patterns

### Traefik with service discovery

Traefik integrates with Docker / Kubernetes service discovery. Decision rejected because:

- The deployment is bare hosts, not Kubernetes — Traefik's strongest features unused
- Traefik's config-file mode (without service discovery) is weaker than nginx for the same use case
- Cross-team familiarity with nginx is far higher than Traefik

If a future migration to Kubernetes happens, Traefik (or Istio Ingress / Cilium Gateway) becomes a more natural fit and would be revisited then.
