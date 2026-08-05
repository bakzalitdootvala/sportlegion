# 0039. Web security posture — threats, defences, and observable security events

- **Status:** Proposed
- **Date:** 2026-04-20
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-20 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0029](0029-ai-security-posture.md) consolidated the OWASP LLM Top 10 for the AI surface: prompt injection, tool-call injection, denial of wallet, PII and secret leakage through model output, overreliance on model answers. What it explicitly scoped out is the **traditional web-security attack surface**: the parts of the OWASP Top 10 that apply regardless of AI — injection, broken access control, insecure deserialisation, SSRF, CSRF, XSS, clickjacking, dependency confusion, and friends.

These are not new threats. They are also not optional threats — a system that handles bookings, payments, and user PII is on the surface that every automated scanner and opportunistic attacker probes daily. The question this ADR answers is the same as [ADR-0029](0029-ai-security-posture.md)'s question for AI: **which threats, which defences, what metrics prove the defences are live**.

Several other ADRs touch web security tangentially: [ADR-0014](0014-auth-jwt-rotation.md) covers authentication, [ADR-0012](0012-log-payload-sanitisation.md) covers log-layer secret leakage, [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) covers tool identity injection, [ADR-0037](0037-dependency-security-and-sbom.md) covers supply chain, [ADR-0038](0038-secrets-rotation-policy.md) covers secrets. This ADR is the consolidation document for what isn't covered elsewhere — traditional web-security threats that benefit from a single threat catalogue plus defence-in-depth mapping.

Threats are labelled `W1`, `W2`, etc. to mirror the `T1…T10` convention of [ADR-0029](0029-ai-security-posture.md).

## Decision

### Threat catalogue

#### W1 — SQL injection

**Threat.** User-controlled input concatenated into SQL queries, allowing arbitrary SQL execution.

**Defences.**
- SQLAlchemy ORM used throughout; raw SQL only in Alembic migrations and vetted read-only analytics queries.
- Every `text()` SQL literal in application code reviewed in code review; parameter binding mandatory.
- `bandit` (in dev deps) flags `B608` (SQL concatenation patterns) at lint time.
- Integration tests include malicious-input fuzzing against every endpoint using Hypothesis ([CONTRIBUTING.md](../../CONTRIBUTING.md)).

**Metrics.** `web_security_event_total{type="sqli_pattern_blocked", source}` — Cloudflare WAF rejections at the edge; application-layer catch is a severity escalator.

#### W2 — Cross-site scripting (XSS)

**Threat.** Unescaped user input rendered into a web response, executing attacker JavaScript in victim browsers.

**Defences.**
- The web frontend (when it exists) uses a framework with default output escaping (React / Svelte / Next — all escape by default).
- Any `dangerouslySetInnerHTML`-equivalent usage requires a reviewed justification and is sanitised through `DOMPurify` (front-end) or `bleach` (backend for email templates).
- API responses are JSON, never HTML — the booking API does not render HTML.
- Content Security Policy header on the web frontend: strict `default-src 'self'`, explicit allowlist for any third-party origin (Stripe checkout domains, etc.). Inline scripts forbidden; inline styles allowed with hashes only.
- CSP violation reports route to `/v1/csp-reports` endpoint, logged and counted.

**Metrics.** `web_security_event_total{type="csp_violation", directive}`, `web_security_event_total{type="xss_attempt_blocked"}`.

#### W3 — Cross-site request forgery (CSRF)

**Threat.** A victim logged into SportLegion in one tab visits an attacker site in another; the attacker site submits state-changing requests authenticated by the victim's cookies.

**Defences.**
- API uses `SameSite=Lax` cookies for the refresh token ([ADR-0014](0014-auth-jwt-rotation.md)) — most CSRF is defeated at the cookie level alone.
- Access token is in a `Bearer` header, not a cookie; JS-origin-only by construction.
- For any endpoint that accepts cookies for state-changing operations (rare by design): double-submit cookie pattern — a CSRF token in both a cookie and a header, compared server-side.
- CORS policy: `allow-origin` is a strict allowlist (frontend origin + admin origin); `Access-Control-Allow-Credentials: true` only for the allowed origins; wildcard `*` is never set.

**Metrics.** `web_security_event_total{type="csrf_token_mismatch"}`, `web_security_event_total{type="cors_rejected_origin", origin}`.

#### W4 — Server-side request forgery (SSRF)

**Threat.** An endpoint that fetches URLs (e.g., document ingestion by URL, image avatar import) can be tricked into fetching internal URLs — `http://localhost:8080/admin`, `http://169.254.169.254/latest/meta-data/`, internal DB connection strings.

**Defences.**
- Outbound HTTP from application code goes through a `SafeHTTPClient` wrapper that:
  - Resolves the target hostname before the request.
  - Rejects resolution to any private, loopback, link-local, or metadata-service IP range (RFC 1918, RFC 6598, RFC 5735 ranges explicitly blocked).
  - Rejects any `file://`, `gopher://`, non-`http(s)` scheme.
  - Enforces a timeout per [ADR-0008](0008-timing-and-ttl-constants.md).
- Egress firewall at the infrastructure layer: application hosts can reach provider API endpoints (OpenAI, Anthropic, payment providers) and nothing else on port 443. Wild-open outbound is explicitly blocked.
- AI document ingestion ([DESIGN.md §Continuous AI ingestion](../DESIGN.md)) uses `SafeHTTPClient` for any URL-based upload path; file-based uploads do not trigger URL fetches at all.

**Metrics.** `web_security_event_total{type="ssrf_blocked", target}`.

#### W5 — Broken access control / IDOR

**Threat.** User A accesses User B's resource by guessing an ID: `/v1/bookings/42`, where 42 happens to be User B's booking.

**Defences.**
- UUID v7 ([ADR-0020](0020-uuid-v7-primary-keys.md)) instead of enumerable integers — attack requires knowing a specific UUID rather than iterating.
- Every resource-serving endpoint checks ownership in the same place: a `require_owner` / `require_role` dependency injected into FastAPI routes, enforcing `Membership` ([DESIGN.md](../DESIGN.md)) against the resource's tenant.
- Integration tests explicitly exercise cross-user access: "user A tries to GET user B's booking → 404 (not 403, to avoid enumeration)".

**Metrics.** `web_security_event_total{type="access_control_denied", endpoint}`.

#### W6 — Insecure deserialisation

**Threat.** Untrusted input deserialised by `pickle`, `marshal`, or a similarly-powerful codec executes attacker code.

**Defences.**
- No `pickle` on any untrusted path. `pickle` usage anywhere in the codebase requires an explicit comment justifying it; CI has a `grep -r 'pickle'` check that fails on new instances without a waiver.
- JSON is the only wire format accepted from clients; Pydantic validates structure before any processing.
- YAML loads use `yaml.safe_load`, never `yaml.load` on untrusted input; `ruff` flags the unsafe variant.
- Message-bus payloads (RabbitMQ per [ADR-0017](0017-rabbitmq-event-bus.md)) are JSON with Pydantic validation on the consumer side.

**Metrics.** `web_security_event_total{type="deserialisation_schema_rejected"}` — Pydantic validation failures at consumer boundaries.

#### W7 — Clickjacking

**Threat.** Attacker embeds the web frontend in an iframe on a malicious site; tricks user into clicking buttons that execute actions on SportLegion.

**Defences.**
- `X-Frame-Options: DENY` header on all HTML responses.
- CSP `frame-ancestors 'none'` as the modern equivalent (both sent for compatibility).
- The API itself serves no HTML, so the attack surface is web-frontend-only.

**Metrics.** Visibility comes via CSP violation reports (W2's metric), not a separate counter.

#### W8 — HTTP security headers hygiene

**Threat.** Missing headers leave gaps that attackers can exploit (MIME-sniffing, HTTPS downgrade, information disclosure).

**Defences.** Every response carries the set:

- `Strict-Transport-Security: max-age=63072000; includeSubDomains; preload`
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY` (see W7)
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: geolocation=(), microphone=(), camera=()` (narrower as features require)
- `Content-Security-Policy: …` (see W2)
- `Cache-Control: no-store` on authenticated responses that shouldn't be cached

All enforced via a single FastAPI middleware (`SecurityHeadersMiddleware`). An integration test asserts the presence and values of every header on representative endpoints.

**Metrics.** Absence monitored via synthetic probes: a missing header on a canary endpoint is an alert.

#### W9 — Dependency confusion / typosquatting / compromised maintainer

**Threat.** Supply-chain attacks via the package ecosystem — installing a malicious package by name collision or via a compromised legitimate package.

**Defences.** Handled in detail by [ADR-0037](0037-dependency-security-and-sbom.md). Summary: `uv.lock` committed, content-hash pinning (the load-bearing control here), SBOM per release, `pip-audit` + `osv-scanner` gating, name-squat on the specific `sportlegion_*` distribution names (PyPI reserves no prefixes), `gitleaks` scanning.

**Metrics.** See [ADR-0037](0037-dependency-security-and-sbom.md).

#### W10 — Authentication attacks (credential stuffing, brute force, token theft)

**Threat.** Password reuse across breached sites; brute-force guessing; refresh-token theft via malware.

**Defences.** Core handled by [ADR-0014](0014-auth-jwt-rotation.md):

- `argon2id` with non-trivial memory cost for password hashing — brute force is computationally expensive.
- Refresh-token rotation with reuse detection — a stolen token is detected on its second use.
- Rate limiting on `/v1/auth/login` — [ADR-0008](0008-timing-and-ttl-constants.md) bucket (e.g., 5 per minute per IP), per user (e.g., 10 per hour per email). Failed login attempts counted separately from successful.
- Credential-stuffing detection: a burst of failed logins across many distinct users from the same IP triggers a Cloudflare WAF rule or an application-layer throttle.
- MFA is *not* in MVP scope but is designed-compatible: the `users` table has a `mfa_enabled` column from day one (nullable, `false` by default).

**Metrics.** `web_security_event_total{type="auth_brute_force_detected", ip}`, `web_security_event_total{type="refresh_token_reuse_detected", user_id}`.

#### W11 — Open redirect

**Threat.** An endpoint that accepts a redirect URL (`?next=…`) lets attackers craft phishing links that appear to come from our domain and redirect to theirs.

**Defences.**
- Redirect targets are always relative URLs (validated server-side); absolute URLs are rejected.
- The small set of legitimate external redirects (payment-provider checkout URLs) are constructed server-side from the provider's response, never from client input.

**Metrics.** `web_security_event_total{type="open_redirect_rejected"}`.

#### W12 — Information disclosure via error messages

**Threat.** Stack traces, internal hostnames, or query details returned in error responses leak internals to attackers.

**Defences.**
- Global error handler returns RFC 7807 Problem Details with a generic message and a correlation ID. Full stack traces and internal context log server-side, never returned to the client.
- Debug endpoints (`/debug/*`) do not exist in production builds; `ENVIRONMENT=production` forces strict error handling.
- Structured-log sanitisation ([ADR-0012](0012-log-payload-sanitisation.md)) catches accidentally-logged secrets, but logs are internal; external responses are the primary concern here.

**Metrics.** `web_security_event_total{type="error_with_trace_leaked"}` — should be zero; any non-zero value is a correctness bug.

### Cross-cutting: CloudFlare WAF

Cloudflare fronts all three origins ([ADR-0031](0031-active-active-application-deployment.md)). Its WAF is configured with:

- OWASP Core Rule Set enabled at medium sensitivity.
- Custom rules for sport-booking-specific patterns (e.g., known bot user agents abusing `/v1/availability/slots`).
- Rate limiting at the edge, complementing application-layer rate limiting.
- Geo-blocking is **not** used (we operate multi-region); country-level telemetry informs custom rules instead.
- Managed Challenge (JS / CAPTCHA) on auth endpoints under suspected attack.

WAF events emit to Cloudflare's analytics; a sync into our Prometheus makes them first-class alongside application-layer defences.

### Testing

- **Web security integration test suite** at `sportlegion_booking/tests/security/` (mirrors `sportlegion_ai/tests/security/` from [ADR-0029](0029-ai-security-posture.md)). One test per `Wn` threat; regressions fail CI.
- **OWASP ZAP baseline scan** weekly against staging; results archived; critical findings block the next production release.
- **Bug bounty framing** (even absent an active programme): a `SECURITY.md` disclosure policy ([SECURITY.md](../../SECURITY.md) already exists) documents how external researchers report findings.

### Artefacts

- `docs/security/web-threats.md` — reader-friendly summary of this ADR.
- `ops/security/zap-baseline/{date}.json` — archived ZAP scan results.
- Grafana dashboard `sportlegion-web-security.json` — WAF event rate, application-layer event rates per `Wn`, auth failure patterns.
- Alertmanager rules for severity-elevating spikes (SQL-injection-blocked rate up 10× is a warning; actual injection at app layer is critical).

## Consequences

**Easier:**

- One catalogue documents what the non-AI security surface defends against and how, with Prometheus counters to prove it.
- Code review has a checklist mapped to `Wn` — each relevant threat to the change can be verified.
- New features add entries to the catalogue rather than scatter security considerations across ADRs.
- Security regressions surface in the test suite; ZAP baseline catches the class of issues static review misses.

**Harder:**

- The catalogue grows with the system. Adding a new kind of endpoint (e.g., file uploads) adds new threats (file-type confusion, zip-bomb) to consider.
- WAF tuning is ongoing work; rules that are too loose miss attacks, rules that are too tight break legitimate traffic.
- The test suite is real infrastructure to maintain; stale tests are worse than missing tests (false assurance).

## Alternatives considered

### Scatter threat mitigations across per-feature ADRs

What we have today implicitly. Fails the "can I see the whole picture in one place" test. Consolidation is the load-bearing value.

### Per-threat ADRs (one ADR per `Wn`)

Maximum fragmentation. Fails cross-reference: a defence that helps both W1 and W5 gets written twice or referenced confusingly.

### Commercial WAF / AppSec tool (Imperva, Cloudflare Enterprise WAF, Akamai)

Strong products, recurring cost, trade custom tuning for managed rules. Cloudflare at the Pro/Business tier is sufficient for the project's scale; commercial deployments could upgrade to Enterprise without changing the application-layer defences this ADR specifies.

### Rely on Cloudflare WAF alone; skip application-layer defences

WAF is the first layer, not the only layer. A defence-in-depth posture assumes the WAF will sometimes miss or misfire; the application layer is the second line. Relying on one is how security programmes get owned when the first layer fails.
