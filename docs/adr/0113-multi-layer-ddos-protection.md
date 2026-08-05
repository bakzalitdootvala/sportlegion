# 0113. Multi-layer DDoS protection and rate limiting

- **Status:** Proposed
- **Date:** 2026-05-21
- **Deciders:** @bakzalitdootvala
- **Revision history:**
  - 2026-05-21 — Proposed (consolidates DDoS + rate-limit controls across the existing Cloudflare edge, Nginx, HAProxy, application, and database layers into one explicit posture; previously these existed implicitly across [ADR-0076](0076-edge-architecture-nginx-sidecar.md) and [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md) without aggregated rate-limit policy).
  - 2026-05-24 — Amended (adds **explicit CAPTCHA placement matrix** with per-endpoint rules, anti-scalper booking-protection logic, server-side Cloudflare Turnstile token validation contract, accessibility-aware fallback patterns, anomaly-driven dynamic CAPTCHA escalation; previous CAPTCHA mention was a single bullet — now a full subsystem).

## Context

A multi-tenant SaaS platform with public ingress is a perpetual DDoS target — both **volumetric** (saturate bandwidth) and **application-layer** (exhaust CPU, DB connections, expensive endpoints). The 9-service architecture amplifies the threat model:

- **Public surfaces**: web (`/api/v1/*`), Telegram webhook, WhatsApp webhook, payment webhooks (Razorpay/Cashfree/Stripe), search APIs, marketing tracking pixels
- **Expensive endpoints**: AI assistant (LLM calls cost ~$0.01-0.05 per request), warehouse queries (heavy ClickHouse joins), search (ElasticSearch aggregations)
- **Per-tenant amplification**: a noisy tenant must not consume resources allocated to others (noisy-neighbour problem)

Without explicit multi-layer protection, a single attacker can:
- Saturate bandwidth → all tenants down
- Burn LLM provider quota → AI assistant disabled across all tenants
- Exhaust Postgres connection pool → all writes fail
- Spike Cloudflare bill → financial damage even when service stays up

The goal is **defence in depth**: each layer rejects the abuse it can recognise, so the next layer sees only legitimate traffic + abuse it can recognise, and so on.

## Decision

**Five-layer DDoS + rate-limit defence: Cloudflare edge → Nginx host → HAProxy → application middleware → database. Each layer enforces its own thresholds. Per-tenant rate limits prevent noisy-neighbour at the application layer. Per-IP rate limits handle non-tenant-attributable abuse. Bot detection and CAPTCHA on signup/auth endpoints. Runbook for active-DDoS event response.**

### Layer 1: Cloudflare edge

Cloudflare sits in front of the platform per [ADR-0076](0076-edge-architecture-nginx-sidecar.md), with PoPs in Mumbai, Chennai, Delhi (per the 2026 IN expansion).

#### Free-tier baseline (always on)

- **Layer 3/4 DDoS scrubbing** — volumetric attacks (UDP flood, SYN flood, amplification) absorbed on Cloudflare's **500 Tbps** network (their published capacity)
- **Bot detection** — basic bot blocking
- **HTTPS/2/3 termination** at edge
- **Geoblock IN-DPDP-blacklisted countries** (when DPDP negative list ever materialises) — currently no countries blocked

#### Pro-tier (~$25/mo per zone) when traffic warrants

- **WAF** with **OWASP Core Rule Set** enabled
- **Rate limiting rules** — per-IP, per-zone, per-path
  - `/api/v1/auth/login`: max 10/min per IP
  - `/api/v1/auth/refresh`: max 60/min per IP
  - `/api/v1/auth/signup`: max 5/hour per IP
  - `/api/v1/payments/webhook/*`: bypass rate limit (provider IPs whitelisted)
  - `/api/v1/ai/*`: max 30/min per JWT user
  - `/*` global: max **12 000/min per IP** — deliberately *above* nginx's 100 r/s (6 000/min) so the layers fire in the intended order; see §Layer ordering below
- **Bot Fight Mode** — challenge bots
- **Custom WAF rules** — block known-bad user-agents, suspicious paths

#### Business-tier (~$200/mo) — the practical ceiling, and what it actually buys

The paid step up is **Super Bot Fight Mode** (heuristic detection of headless browsers, known automation frameworks and definite bots), higher rate-limit rule counts, and **Argo Smart Routing** (latency optimisation through Cloudflare's backbone). That, together with the rate limiting, Turnstile placement and custom WAF rules already described above, is the ceiling of what money can buy short of Enterprise.

**Explicitly *not* on Business, and this matters for planning:**

- **Bot Management** (ML bot score 1-99, the `likely automated` class) is a separate **Enterprise** subscription, quoted per account — not a $200 upgrade. Cloudflare disables Super Bot Fight Mode when Bot Management is purchased, because they overlap.
- **Magic Transit** (L3 DDoS protection for traffic that never reaches HTTP) is **Enterprise-only**.

The escalation plan therefore does **not** route through Bot Management. The anti-scalper problem it would have solved — scripted clients racing to book a popular class the moment registration opens — is already solved on our side of the boundary: Turnstile is escalated automatically when `available_slots / capacity < 0.20` (see the CAPTCHA matrix below), which gates exactly the window a scalper cares about and costs nothing. Enterprise becomes a conversation only if the platform acquires real commercial traffic and an attacker profile that heuristic detection provably misses.

At the reference deployment's scale: stay on Free + selective Pro when traffic justifies. Documented as cost progression in [ADR-0033](0033-cost-model-methodology.md).

#### Origin protection

- Origin server IPs **never disclosed** in DNS — only Cloudflare proxy IPs published
- **Origin-pinning**: nftables on each host accepts `:443` traffic **only from Cloudflare IP ranges** (per [ADR-0112](0112-host-hardening-firewall-docker.md))
- **Authenticated Origin Pulls** (Cloudflare → origin via mTLS with Cloudflare-signed cert) so origin can verify request actually came from Cloudflare
- Cloudflare IP list refreshed daily from `https://www.cloudflare.com/ips-v4/` via cron; nftables set updated atomically

### Layer ordering — outer layers must be looser than inner ones

Layered rate limiting only works if each layer is **looser than the one behind it**. If the outer layer is stricter, the inner one can never be reached, and every threshold below the outermost becomes documentation rather than defence.

| Layer | Per-IP ceiling | Role |
|---|---|---|
| Cloudflare | 12 000/min (200 r/s) | Absolute ceiling. Nothing legitimate approaches it; crossing it means a volumetric attack, and it is absorbed off-origin |
| Nginx | 6 000/min (100 r/s) | **The binding limit.** This is the layer that actually rejects abusive-but-not-volumetric traffic, close to the origin where per-endpoint context exists |
| Per-endpoint zones | 10/min login, 5/hour signup, 30/min AI | Where the real business thresholds live |

The ordering is also why the *coarse* limit sits outside and the *precise* ones inside: Cloudflare sees an IP and a path, while nginx additionally sees the JWT, the tenant and the endpoint's cost class. Pushing the binding decision outward would mean deciding with less information.

**The failure mode this ordering avoids** is inversion: an outer cap below the inner one silently disables everything beneath it. With a 1 000/min edge cap against a 6 000/min nginx limit, nginx would never once reject a request, and a reader would reasonably conclude the platform had two independent per-IP defences when it had one.

### Layer 2: Nginx host (per-IP rate limit + connection limit)

In Nginx config (`ops/edge/nginx.conf`), per-host:

```nginx
# ============================================================
# Rate limit zones — shared memory, per-IP keying
#
# global_rate is the *binding* per-IP limit for ordinary traffic: 100 r/s
# (6 000/min) against Cloudflare's 12 000/min outer cap, so this layer is the
# one that actually rejects, and Cloudflare is the ceiling above it.
# ============================================================
limit_req_zone $binary_remote_addr zone=global_rate:32m rate=100r/s;
limit_req_zone $binary_remote_addr zone=auth_rate:16m rate=10r/m;
limit_req_zone $binary_remote_addr zone=signup_rate:8m rate=5r/h;
limit_req_zone $binary_remote_addr zone=ai_rate:16m rate=30r/m;
limit_req_zone $binary_remote_addr zone=webhook_rate:16m rate=200r/s;

# Connection limit zone
limit_conn_zone $binary_remote_addr zone=per_ip_conn:32m;

# Slow-loris defence
client_body_timeout 10s;
client_header_timeout 10s;
client_max_body_size 10M;          # cap upload size
keepalive_timeout 65;
keepalive_requests 100;

# Buffer limits
client_body_buffer_size 128k;
client_header_buffer_size 1k;
large_client_header_buffers 4 4k;

server {
    listen 443 ssl http2;
    server_name api.sportlegion.com;

    # Apply global rate limit
    limit_req zone=global_rate burst=200 nodelay;
    limit_conn per_ip_conn 50;

    location /api/v1/auth/login {
        limit_req zone=auth_rate burst=5 nodelay;
        proxy_pass http://haproxy_app/auth/login;
    }

    location /api/v1/auth/signup {
        limit_req zone=signup_rate;
        proxy_pass http://haproxy_app/auth/signup;
    }

    location /api/v1/ai/ {
        limit_req zone=ai_rate burst=10 nodelay;
        proxy_pass http://haproxy_app/ai/;
    }

    location /webhooks/ {
        limit_req zone=webhook_rate burst=500 nodelay;
        # Provider IPs whitelisted via Cloudflare WAF + nftables; rate limit is anti-runaway
        proxy_pass http://haproxy_app/webhooks/;
    }

}
```

Nginx must be **told** to return 429: `limit_req` defaults to **503** and emits no `Retry-After`. The server block sets `limit_req_status 429;` and adds `Retry-After` via `add_header ... always`. An `if ($limit_req_status = REJECTED)` block is *not* the way to do this — `if` runs in the rewrite phase while `limit_req` runs in preaccess, so the variable is still unset when the condition is evaluated and the block never fires. Response is logged with structured `event=ratelimit.nginx.exceeded` per [ADR-0110](0110-log-storage-loki-clickhouse.md).

### Layer 3: HAProxy (connection-level limits + stick-table abuse tracking)

In `ops/edge/haproxy-app.cfg`:

```
global
    maxconn 8192
    # No nbproc: multi-process mode was deprecated in HAProxy 2.0 and removed in
    # 2.5 — a current HAProxy refuses to start if it is present. Threads only.
    nbthread 4
    cpu-map auto:1/1-4 0-3

defaults
    mode http
    timeout connect 5s
    timeout client 30s
    timeout server 30s
    timeout queue 60s
    maxconn 8192

# Stick-table for tracking abuse per source IP
backend per_ip_track
    stick-table type ip size 1m expire 30m \
        store conn_cur,conn_rate(10s),http_req_rate(10s),http_err_rate(10s)

frontend api_in
    bind 127.0.0.1:8080
    default_backend app_workers

    # Track per-source-IP rates
    http-request track-sc0 src table per_ip_track

    # Reject if abuse heuristics tripped:
    # >50 concurrent connections from one IP
    http-request deny if { sc0_conn_cur gt 50 }
    # >100 conn-rate per 10s
    http-request deny if { sc0_conn_rate gt 100 }
    # >500 req-rate per 10s
    http-request deny if { sc0_http_req_rate gt 500 }
    # >50 error-rate per 10s (sign of fuzzing / scanning)
    http-request deny if { sc0_http_err_rate gt 50 }

backend app_workers
    balance leastconn
    option httpchk GET /healthz
    http-check expect status 200

    server uvicorn1 127.0.0.1:8001 check inter 5s fall 3 rise 2 maxconn 1024
    server uvicorn2 127.0.0.1:8002 check inter 5s fall 3 rise 2 maxconn 1024
    server uvicorn3 127.0.0.1:8003 check inter 5s fall 3 rise 2 maxconn 1024
    # ...
```

HAProxy's stick-table is the **memory-efficient abuse tracker** — even if Nginx misses a pattern, HAProxy catches it.

### Layer 4: Application middleware (slowapi per-tenant + per-user)

`slowapi` is already in the booking dependencies. Apply consistently across all 9 services via shared middleware:

```python
# ops/middleware/rate_limit.py (shared library)
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

# Per-tenant limiter — keyed by tenant_id from JWT
def tenant_key(request):
    jwt_payload = request.state.jwt_payload
    return f"tenant:{jwt_payload['tnt']}"

# Per-user limiter — keyed by user_id from JWT
def user_key(request):
    jwt_payload = request.state.jwt_payload
    return f"user:{jwt_payload['sub']}"

# Per-IP fallback for unauth endpoints
ip_limiter = Limiter(key_func=get_remote_address, storage_uri="redis://...")
tenant_limiter = Limiter(key_func=tenant_key, storage_uri="redis://...")
user_limiter = Limiter(key_func=user_key, storage_uri="redis://...")
```

Per-endpoint limits, examples:

```
booking_create:        50/min per user;  500/min per tenant
booking_list:         200/min per user; 2000/min per tenant
ai_conversation:       20/min per user;  100/min per tenant  (LLM cost)
ai_recommendation:     60/min per user;  500/min per tenant  (cached)
search_catalog:       100/min per user; 1000/min per tenant
admin_global_search:   60/min per staff session
warehouse_query:       30/min per staff session  (heavy queries)
campaign_dispatch:     10/min per tenant         (marketing rate cap)
```

Shared Redis stores rate-limit counters (per [ADR-0031](0031-active-active-application-deployment.md) shared Redis exists). Distributed across all hosts so per-tenant cap is global, not per-host.

#### Cost-cap circuit breaker for LLM-class endpoints

For endpoints calling external LLM (per [ADR-0024](0024-multi-provider-chat-model-router.md), [ADR-0101](0101-multi-region-llm-routing-sarvam.md)):

- Per-tenant **monthly cost cap** (configurable; default **$50**, roughly 10× the reference tenant's expected AI spend, so it bounds an abuse case without tripping on normal growth)
- Tracked via `llm_request_cost_inr_total` metric
- When 80% of cap reached → notify tenant operator (in-app + email)
- When 100% reached → AI features auto-disabled for that tenant for the rest of the period (degrade gracefully — booking still works)
- Operator can override via admin (signed override audited)
- **The cut-off must not depend on the feature-flag server.** Per [ADR-0034](0034-feature-flags-progressive-delivery.md), the Unleash SDK is **fail-static**: during an Unleash outage it keeps serving the last state it fetched, so a kill switch living only in Unleash cannot turn spend off exactly when it most needs to. The LLM cost cut-off is therefore evaluated from an **environment variable / Vault KV key first**, with the flag consulted only afterwards — a runaway-cost breaker wired solely to a remote flag service is a breaker that fails open on cost

This is **assume-breach** posture for LLM cost: a compromised user account cannot bankrupt the tenant via runaway AI calls.

### Layer 5: Database (PgBouncer + Postgres timeouts)

In PgBouncer (per [ADR-0072](0072-database-per-service.md)):

```
[pgbouncer]
listen_port = 6432
listen_addr = 10.0.0.X
auth_type = scram-sha-256
auth_query = SELECT usename, passwd FROM pg_shadow WHERE usename = $1
auth_user = pgbouncer_auth   # minimal role; only permission is executing auth_query
pool_mode = transaction
max_client_conn = 2000          # cap inbound
# Per-pool sizes are declared in ADR-0072 §Connection pooling (30 / 20 / 20 / 30 /
# 10 / 15 by pool) and set per (database, user) in [databases]; this default only
# applies to a pool that ADR-0072 does not name.
default_pool_size = 10
reserve_pool_size = 5
reserve_pool_timeout = 3
server_lifetime = 3600
server_idle_timeout = 600
query_timeout = 30              # kill queries running > 30s
query_wait_timeout = 5          # max wait for available pool slot
```

In Postgres `postgresql.conf`:

```
# Per-statement timeout
statement_timeout = '30s'

# Idle-in-transaction timeout (defence against leaked transactions)
idle_in_transaction_session_timeout = '60s'

# Max connections (PgBouncer pools beyond this)
max_connections = 200

# Connection limits per user
# Set per-role via SQL:
# ALTER ROLE booking_app CONNECTION LIMIT 60;
# ALTER ROLE booking_replica_reader CONNECTION LIMIT 10;
```

**Backpressure flows up**: if PgBouncer queue saturates → PgBouncer rejects → app sees `pool exhausted` error → returns 503 → HAProxy circuit-breaker opens → users see "service temporarily unavailable" rather than infinite hang. This is the **fail-fast** + **shed-load** pattern — degrades gracefully under DDoS rather than collapsing.

### Bot detection and CAPTCHA

**Cloudflare Turnstile** is the platform's CAPTCHA — privacy-respecting, free, no Google reCAPTCHA dependency, no third-party tracking, accessible (renders no visible challenge in 99% of cases for legitimate users).

#### CAPTCHA placement matrix

Every public endpoint is classified into one of four CAPTCHA modes:

| Mode | When to apply | Where used |
|---|---|---|
| **Always-on** | Endpoint is high-value abuse target; CAPTCHA cost is negligible vs abuse cost | Signup, password reset, marketing lead capture, public booking of scarce slots |
| **Conditional** | Apply only when an abuse signal triggers (failed attempts, anomaly score) | Login (after 3 failed attempts in 10 min), search (after rate-limit threshold approach), booking (when slot fill > 80%) |
| **Off** | Endpoint is internal-traffic-only or has stronger native protection | Service-to-service (mTLS + JWT instead), webhooks (provider IP + HMAC), authenticated user endpoints |
| **Custom challenge** | Endpoint has unique threat model | Multi-step booking flows; financial confirmation flows |

#### Endpoint-by-endpoint matrix

| Endpoint | Mode | Threshold / condition | Rationale |
|---|---|---|---|
| `POST /api/v1/auth/signup` | **Always-on** | Every request | Bot signup is the #1 platform-spoof vector |
| `POST /api/v1/auth/password-reset` | **Always-on** | Every request + 5/hour IP cap | Prevents enumeration attacks |
| `POST /api/v1/auth/login` | **Conditional** | After 3 failed attempts in 10 min per IP+username | UX-friendly for legit users; brutal for credential-stuffing bots |
| `POST /api/v1/auth/refresh` | **Off** | n/a | Already authenticated context; refresh token is the trust |
| `POST /api/v1/bookings` | **Conditional** | When `available_slots / capacity < 0.20` for the resource (high-demand) | Anti-scalper for popular Yoga / class slots that would be bot-snatched |
| `GET /api/v1/catalog/search` | **Conditional** | When per-IP search rate exceeds 30/min (suggests scraping) | Allow legitimate search; throttle scrapers |
| `GET /api/v1/catalog/suggest` (autocomplete) | **Off** | n/a | High frequency by design; abuse handled at rate-limit layer |
| `POST /api/v1/marketing/lead-capture` | **Always-on** | Every request | Public form; bots love it |
| `POST /api/v1/marketing/newsletter-signup` | **Always-on** | Every request | Public form; bots love it |
| `POST /api/v1/feedback/submit` (future) | **Always-on** | Every request | Public; spam target |
| `POST /api/v1/payments/charges` | **Custom** | Risk score from Razorpay/Stripe + 3DS challenge | Provider-native fraud detection (NOT Turnstile here) |
| `POST /webhooks/*` (Razorpay, Cashfree, Stripe, Telegram, WhatsApp) | **Off** | Provider IP allowlist + HMAC signature verify | Automated origin; CAPTCHA inappropriate |
| `GET /api/v1/admin/*` (staff endpoints) | **Off** | Staff JWT + IP allowlist | Internal access |
| `POST /api/v1/conversations/{id}/message` (AI) | **Conditional** | When per-user rate > 20 in 5 min (suggests bot-driven cost-burn attack) | Protects LLM cost cap |
| `POST /api/v1/auth/2fa-verify` | **Conditional** | After 3 failed 2FA attempts | Defence against 2FA-bypass attacks |

#### Server-side validation contract

Client receives Turnstile widget config from server:

```json
{
  "captcha": {
    "required": true,
    "site_key": "0x4AAAAAAA-PUBLIC-SITE-KEY",
    "action": "auth.signup"
  }
}
```

Client renders Turnstile widget; user solves; client submits with form including `cf-turnstile-response` field.

**Server-side validation is mandatory** (client-only is bypassable):

```python
# Pseudo-code — actual implementation per service
async def verify_turnstile(token: str, expected_action: str, source_ip: str) -> bool:
    response = await httpx.post(
        "https://challenges.cloudflare.com/turnstile/v0/siteverify",
        data={
            "secret": vault.get_secret("turnstile/secret_key"),
            "response": token,
            "remoteip": source_ip,
        },
    )
    result = response.json()
    return (
        result["success"]
        and result["action"] == expected_action  # action-pinning
        and (now() - parse_iso(result["challenge_ts"])).seconds < 300  # token freshness
    )
```

**Action-pinning** (`expected_action`) prevents replay across endpoints — a token issued for `signup` cannot be reused for `password-reset`.

**Token freshness window** (5 min) limits replay windows.

**Per-tenant configuration** (admin override): tenant operator can configure CAPTCHA mode per endpoint (e.g., disable conditional CAPTCHA on booking if their member-base is bot-clean and they want frictionless UX). Default = matrix above.

#### Anomaly-driven dynamic escalation

When the multi-layer DDoS detection (Cloudflare + Nginx limit_req + HAProxy stick-table abuse + slowapi per-tenant) registers an attack pattern targeting any endpoint, **CAPTCHA mode globally escalates** for the affected paths:

- Conditional → Always-on for next 1 hour
- Off → Conditional with low threshold for next 1 hour

Operator can manually toggle "Under Attack Mode" via admin dashboard which sets all conditional/off endpoints to always-on for a duration.

#### Accessibility fallback

Cloudflare Turnstile passes WCAG 2.1 AA; renders no visible challenge to ~99% of legitimate users. For edge cases:

- **The accessibility path is the code-based path, and it is a designed route rather than a consolation prize.** Cloudflare deliberately ships **no audio challenge** in Turnstile — their stated reasoning is that audio CAPTCHAs are solved by humans only ~31% of the time and by bots more than 85% of the time, which makes them worse than no challenge at all. So any user who cannot complete Turnstile — screen-reader and other assistive-technology users included — takes the **email-code** route (signup) or **SMS OTP** (login), bypassing the challenge entirely. This is the primary accessibility path, documented and tested as such.
- **Users behind privacy-protective VPNs / anonymisers** that fail Turnstile take the same email-code / SMS-OTP route; operator-mediated support contact for anything else
- **Genuine support escalation**: documented support channel for users repeatedly failing CAPTCHA — manual verification

Never lock out a user who fails CAPTCHA twice — always offer fallback path.

#### What CAPTCHA does not protect against

- **Determined CAPTCHA-solving services** (2Captcha, Anti-Captcha) — paid human-in-the-loop solvers; CAPTCHA cannot stop a determined attacker willing to pay $1-3 per 1000 solves. Defence: combine with rate-limiting and behavioural anomaly detection.
- **Authenticated bot abuse** (compromised user account scripted) — CAPTCHA already passed at signup; need behavioural detection at endpoint layer
- **DDoS at L3/L4** (volumetric) — Cloudflare scrubs at edge before Turnstile applies

#### Operational metrics

Per-endpoint observability:
- `captcha_challenge_served_total{endpoint, tenant, mode}` — Turnstile widget shown
- `captcha_success_total{endpoint, tenant, mode}` — verified
- `captcha_failure_total{endpoint, tenant, mode, reason}` — failed (timeout, fraud, action-mismatch)
- `captcha_escalation_total{endpoint, tenant}` — anomaly-driven escalation triggered

Loki query for CAPTCHA failure pattern: `{event="captcha.failed"} | rate(5m) > 10` → alert.

#### Cost

Cloudflare Turnstile is **free**. Server-side validation API is free. No per-request cost. Bandwidth incremental cost negligible.

### Webhook origin enforcement (separate from CAPTCHA)

Webhook endpoints have NO CAPTCHA — they are automated origin. Protection is:

1. **Cloudflare WAF rule**: source IP must match provider's published IP allowlist
2. **nftables level**: same allowlist enforced at network layer (per [ADR-0112](0112-host-hardening-firewall-docker.md))
3. **HMAC signature verification** at handler entry (per [ADR-0093](0093-india-payment-providers.md), [ADR-0094](0094-whatsapp-business-api-bsp.md))
4. **OPA policy** validates source IP at authz layer (per `ops/security/policies/webhook_origins.rego`)

Multi-layer; CAPTCHA inappropriate for webhooks.

### Per-tenant noisy-neighbour protection

Beyond rate limits, **resource-pool sharding** when scale justifies:

- **Tenant tiers** (Starter / Growth / Scale / Enterprise per [ADR-0108](0108-per-region-pricing-policy.md)) get different rate-limit defaults
- **Enterprise tenants** get isolated worker pools (HAProxy backend reserved per `tenant_id` header)
- **Fair-queueing** at HAProxy (when one tenant saturates, others still get scheduled)

Initially uniform; per-tier sharding activated when scale crosses threshold.

### DDoS event runbook

`docs/runbooks/ddos-event-response.md`:

#### Detection signals
- Cloudflare alerts (volumetric / L7 attack)
- Spike in `nginx_ratelimit_exceeded_total`, `haproxy_denied_conn_total`
- Spike in `app_request_duration_seconds` p99
- Spike in `pgbouncer_pool_exhausted_total`
- User reports / status page complaints

#### Triage (first 5 minutes)
1. **Confirm** real attack (not legitimate traffic spike during marketing event)
2. **Classify**: volumetric (L3/4) or application (L7)? Single source or distributed?
3. **Activate** Cloudflare "Under Attack Mode" if L7-attack confirmed
4. **Snapshot** stick-table top offenders, geo distribution, target paths

#### Containment (next 15 minutes)
- L3/4 → Cloudflare handles; verify scrubbing engaged; consider Magic Transit if sustained
- L7 → tighten Cloudflare WAF rules, lower per-IP limits in Nginx (live config reload), block specific source IPs/ASNs
- Per-tenant abuse → contact tenant operator, suspend tenant temporarily if needed
- LLM cost burn → activate per-tenant cost-cap (if not already)

#### Communication
- Status page update (statuspage.io or self-hosted)
- Affected-tenant notification per [ADR-0099](0099-multi-jurisdiction-breach-response.md) availability incident path

#### Postmortem
- Filed in `docs/incidents/` per [ADR-0099](0099-multi-jurisdiction-breach-response.md)
- Threshold tuning recommendations
- WAF rule additions persisted

### What this ADR does not promise

- **No protection against insider abuse** — separate concern (admin RBAC, audit log per [ADR-0011](0011-interaction-log-vs-audit-log.md))
- **No protection against legitimate-looking traffic at scale** — bot management with ML scoring (Cloudflare Business tier) addresses, but is paid
- **No protection against DDoS targeting Cloudflare itself** — Cloudflare's problem, not ours

## Consequences

**Easier:**

- **Layered defence** — each layer rejects what it can recognise; surviving abuse is increasingly small
- **Per-tenant isolation** — noisy tenant cannot impact others
- **LLM cost protection** — runaway AI usage capped per tenant, prevents financial DoS
- **Backpressure flows correctly** — DB-saturation triggers app 503 → HAProxy circuit-break → graceful degradation, not collapse
- **Visibility** — every layer logs rate-limit events to Loki; dashboards aggregate per-layer
- **Cost-effective at scale** — Cloudflare Free covers most baseline; Pro tier when justified; Business reserved for genuine enterprise scale

**Harder:**

- **Tuning thresholds** is ongoing — too tight blocks real users, too loose blocks nothing. Initial values are conservative; tuned via Loki analytics.
- **Per-tenant cost-cap** requires good cost telemetry — depends on per-call cost recording (per [ADR-0033](0033-cost-model-methodology.md))
- **Cloudflare Pro tier costs $25/mo per zone** — accepted; small absolute amount, large value
- **Runbook quarterly drill** — DDoS scenario added to tabletop exercise rotation per [ADR-0099](0099-multi-jurisdiction-breach-response.md)
- **Turnstile integration** for signup/auth endpoints adds slight UX friction for legit users — accepted as standard cost of operating a public service

## Alternatives considered

### Cloudflare Free tier only (no Pro)

Decision considered for the earliest deployment stage. Adopted as **starting position**: stay on Free until either traffic warrants or a real attack motivates upgrade. Pro is documented as the next step, not the immediate baseline.

### AWS Shield / Akamai / Imperva / Fastly DDoS protection

Decision rejected — vendor concentration on Cloudflare is acceptable at this scale; multi-vendor DDoS is an enterprise concern, not one this deployment carries.

### Skip application-layer rate limiting (rely on Cloudflare + Nginx alone)

Decision rejected — per-tenant noisy-neighbour and per-user LLM cost-cap require application-level context (JWT claims). Edge layers cannot enforce these.

### Per-endpoint distinct microservice (sharding by attack surface)

Decision rejected — already have 9 services with shared edge stack; further sharding doesn't change DDoS posture, only operational complexity.

### Self-hosted DDoS protection (e.g. nftables-only with sophisticated filtering)

Decision rejected — Cloudflare's 500 Tbps capacity is unmatched at this deployment's infrastructure cost. Self-hosting DDoS protection would require massive bandwidth provisioning. Cloudflare partnership is correct.

## See also

- [ADR-0006](0006-fail-open-for-auxiliary-systems.md) — fail-open principle for non-critical systems (complementary: critical systems fail-closed under DDoS)
- [ADR-0008](0008-timing-and-ttl-constants.md) — timing constants (rate-limit thresholds documented here cross-reference)
- [ADR-0011](0011-interaction-log-vs-audit-log.md) — rate-limit events to audit log
- [ADR-0014](0014-auth-jwt-rotation.md) — auth flow rate-limit-aware
- [ADR-0024](0024-multi-provider-chat-model-router.md) — LLM provider router consumes cost-cap signals
- [ADR-0031](0031-active-active-application-deployment.md) — shared Redis for distributed rate-limit counters
- [ADR-0033](0033-cost-model-methodology.md) — cost telemetry feeds per-tenant cost-cap
- [ADR-0034](0034-feature-flags-progressive-delivery.md) — Unleash is fail-static, so the LLM cost cut-off carries a flag-server-independent second tier
- [ADR-0072](0072-database-per-service.md) — PgBouncer placement
- [ADR-0076](0076-edge-architecture-nginx-sidecar.md) — edge architecture this builds on
- [ADR-0078](0078-inter-service-event-taxonomy.md) — `ratelimit.exceeded.v1` event for analytics
- [ADR-0090](0090-edge-load-balancing-nginx-haproxy.md) — Nginx + HAProxy stack
- [ADR-0099](0099-multi-jurisdiction-breach-response.md) — DDoS event treated as availability incident in runbook
- [ADR-0101](0101-multi-region-llm-routing-sarvam.md) — LLM router with cost awareness
- [ADR-0107](0107-marketing-service-bounded-context.md) — marketing campaign-dispatch rate cap (uses this framework)
- [ADR-0108](0108-per-region-pricing-policy.md) — tenant tiers drive rate-limit defaults
- [ADR-0110](0110-log-storage-loki-clickhouse.md) — rate-limit events logged here
- [ADR-0112](0112-host-hardening-firewall-docker.md) — host firewall as first internal-facing layer
