# 0080. Service-to-service authentication — JWT service identity + mTLS, SPIFFE-compliant naming, OPA policy enforcement

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:**
  - 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).
  - 2026-05-19 — Amended (per [ADR-0111](0111-zero-trust-security-posture.md): JWT `sub` claim and Vault-issued cert subject follow **SPIFFE Identifier** convention `spiffe://sportlegion.internal/service/{service-name}`; service-to-service JWT TTL reduced from 15 minutes to **5 minutes** for tighter blast-radius; **AuthorizationPolicy enforcement delegated to standalone OPA sidecar** with policies in `ops/security/policies/*.rego` rather than implicit JWT scope checks scattered across service code).

## Context

[ADR-0002](0002-service-boundaries.md) sets the foundational rule: "the same authentication and authorization apply to internal callers as to external ones." For most cross-service interactions this is achieved by services calling each other on behalf of an end-user — the user's JWT is forwarded, downstream service applies the same auth as it would for a direct user call.

But not every cross-service call carries a user identity:

- `sportlegion_warehouse` runs scheduled jobs (every hour, every day) that read from `sportlegion_booking`'s public API to enrich the warehouse. There is no user.
- `sportlegion_ai` ingests catalog updates by calling `sportlegion_booking`'s service catalog endpoint. There is no user — this is a periodic background job.
- `sportlegion_search` rebuilds indexes by replaying events from RabbitMQ but occasionally needs to fetch full state from `sportlegion_booking` for reconciliation. No user context.
- `sportlegion_notifications` calls `sportlegion_booking` for the user's preferred locale and contact preferences when a notification needs to be assembled. The notification is *for* a user, but the call is service-to-service.
- The Debezium connector in the warehouse needs Postgres credentials to read the WAL — but those are dynamic credentials from Vault per [ADR-0077](0077-secrets-management-vault.md), not service-to-service HTTP auth.

Without an explicit answer for these cases, services tend to drift toward one of the failure modes warned about in [ADR-0002](0002-service-boundaries.md):

- A shared "service token" with broad permissions
- An "internal endpoint" without auth
- Direct database access bypassing the service entirely

The decision needs an **identity layer** for services and a **transport layer** that complements it.

## Decision

Two complementary layers protect inter-service traffic:

1. **Application-layer identity**: each service has a **service identity** represented as a short-lived JWT issued by Vault. Services authenticate to other services with their own JWT, scoped by per-service permissions. The receiving service applies the same auth middleware as for user JWTs, and authorisation is based on the service's scoped claims.

2. **Transport-layer encryption + identity**: between Nginx sidecars on different hosts, **mTLS** is enforced via certificates issued by an internal CA backed by Vault PKI (per [ADR-0077](0077-secrets-management-vault.md)). Each service's nginx presents a certificate identifying it; the receiving nginx validates against the CA and the Subject Alternative Name.

These layers are independent — both must succeed for a cross-host call to be served. mTLS at the transport ensures only valid services on valid hosts can reach the endpoint at all; JWT at the application layer ensures the calling service has the specific scope to perform the operation.

### JWT service identity

Each service has a Vault-issued **service-identity token** with these claims:

| Claim | Value | Purpose |
|---|---|---|
| `sub` | `spiffe://sportlegion.internal/service/{name}` | SPIFFE Identifier of the calling service (not a user) |
| `iss` | `sportlegion-vault` | Token issued by Vault |
| `aud` | `sportlegion-{target-service}` | Specific target service this token is meant for; receiver rejects mismatched audience |
| `iat` | unix timestamp | Issued-at |
| `exp` | unix timestamp | Expires after 5 minutes |
| `scope` | space-separated scope strings | Specific permissions (see below) |
| `tnt` | tenant_id or `*` | Tenant scope; `*` indicates platform-level operation |
| `jti` | UUID | Unique token id for revocation tracking |

The token is signed by Vault's JWT secret engine using RS256. Vault rotates the signing key every 90 days with a 7-day overlap window for in-flight tokens.

### Per-service scopes

Each service has a fixed set of allowed scopes when calling other services:

| Caller | Allowed scopes when calling booking | Allowed scopes when calling other services |
|---|---|---|
| `sportlegion_ai` | `catalog:read`, `service:read`, `availability:read`, `user:read` (only for HITL flows) | (none for other services) |
| `sportlegion_warehouse` | `catalog:read`, `audit:read` | `payments:audit:read`, `notifications:audit:read`, `search:audit:read` |
| `sportlegion_search` | `catalog:read`, `service:read`, `trainer:read`, `location:read` | (none) |
| `sportlegion_notifications` | `user:read`, `user:preferences:read` | (none) |
| `sportlegion_realtime` | `class:read`, `availability:read`, `service:read` | (none) |
| `sportlegion_payments` | `booking:read`, `booking:status:write` (atomic transition on payment) | (none) |
| `sportlegion_bot` (when acting on behalf of an unauthenticated webhook) | (very narrow — only `webhook:process` to a webhook handler) | (none) |

Scopes are **least-privilege**. A service cannot have `*:write` permissions on another service's domain except via explicit narrow scopes (e.g. payments → booking has `booking:status:write` to mark a booking paid).

### Token issuance

A service obtains a service-identity token by:

1. Authenticating to Vault with its AppRole (per [ADR-0077](0077-secrets-management-vault.md)) — Vault Agent handles this transparently
2. Requesting a JWT from Vault's JWT secret engine with the desired audience and scope: `vault read jwt/issue/sportlegion-{caller} target=sportlegion-{target} scope="..."`
3. Vault validates that the caller's policy allows issuing tokens for that target with that scope; if so, returns a signed JWT
4. The JWT is short-lived (**5 min**); Vault Agent refreshes ahead of expiry

The Vault policy for `sportlegion-{caller}` enumerates which targets and scopes that caller can request. A misconfigured caller cannot mint tokens with elevated scopes — Vault refuses.

### Receiving service: middleware

The auth middleware in each service handles **both** user JWTs and service-identity JWTs uniformly:

1. Decode JWT, verify signature against expected issuer key (Vault for service tokens, our auth service for user tokens — both signed by RS256 keys retrieved from Vault)
2. If `sub` starts with `spiffe://` → service-identity token; parse the trust domain and path, populate `request.state.service_caller = '{service-name}'` (the final path segment), `request.state.spiffe_id`, `request.state.is_service = True`. The middleware **rejects** a `spiffe://` subject whose trust domain is not `sportlegion.internal`, rather than falling through to the user branch
3. Otherwise → user token; populate `request.state.user_id = '...'`, etc., as today

The discriminator is load-bearing and easy to get wrong. If `sub` carries the SPIFFE form while the middleware tests `sub.startswith("service:")`, a SPIFFE subject fails that test, so a service token is misclassified as a *user* token and the service's own URI lands in `request.state.user_id` — no scope check, no service audit entry. The predicate and the claim format are one decision, not two.
4. The endpoint authorises based on what's in `request.state` — endpoints can require user identity, service identity, or either

Audit-log middleware records:
- For user calls: subject = user_id
- For service calls: subject = the full SPIFFE ID `spiffe://sportlegion.internal/service/{caller}`, with a note indicating it is a service call

### Tenant context for service calls

A service calling on behalf of a tenant operation (e.g. notifications service preparing a notification for tenant `abc`) sets `tnt` claim to that tenant's UUID. The receiving service applies the same RLS context (`SET LOCAL app.current_tenant`) per [ADR-0075](0075-row-level-security.md) — there is no special "service can read across tenants" path.

For platform-level cross-tenant operations (warehouse aggregation), the service requests a token with `tnt = "*"` and `scope = "platform:cross-tenant:read"`. The receiving service then uses a privileged DB user (`*_audit_reader` per [ADR-0072](0072-database-per-service.md), or `platform_admin` if BYPASSRLS is needed) — but only if the JWT scope authorises it. JWT scope is the gate; DB user is the mechanism.

### Authorisation: OPA sidecar, not in-service scope checks

The scope table above says *what a caller may request*; it does not say *where the check runs*. That check does not live in application code.

The obvious placement — each service's middleware comparing the token's `scope` claim against a per-endpoint requirement in its own source — has three failure modes that only appear at scale: the same rule gets written nine times and drifts; changing a rule needs nine deploys; and there is no way to answer "what is the current authorisation posture of the platform?" without reading nine codebases.

Authorisation is therefore a **standalone OPA sidecar** per host:

- Policies live in `ops/security/policies/*.rego`, version-controlled and reviewed as code, distributed as OPA bundles over the WireGuard mesh (port 8181, [ADR-0112](0112-host-hardening-firewall-docker.md)).
- The nginx sidecar calls OPA over the loopback with the decoded token claims, the HTTP method and the request path; OPA returns allow/deny. The application never sees a request that OPA denied.
- The service's own middleware keeps doing **authentication** — signature, `iss`, `aud`, `exp`, and the SPIFFE-subject discrimination above — and populates `request.state`. It no longer does **authorisation** for service-to-service calls.
- OPA decision logs are shipped to Loki, so "which service was denied what, when" is a query rather than a code read.

The scope strings in the per-service table are the *inputs* to those policies, not a parallel enforcement path. A scope that no `.rego` rule consumes grants nothing.

End-user authorisation (tenant membership, role checks on user-facing endpoints) stays in the application, where it belongs — it depends on database state that OPA has no view of. OPA's remit is the service-to-service edge.

### mTLS at transport

Cross-host inter-service traffic is **always** over mTLS. Same-host traffic (between services on the same physical host, going through their respective nginx sidecars) uses mTLS to remain consistent — the cost is negligible.

Certificates are issued by **Vault's PKI engine** (per [ADR-0077](0077-secrets-management-vault.md)):

- **Internal CA**: `pki/internal/sportlegion-internal` — root or intermediate CA stored in Vault, rotated every 5 years
- **Service certificates**: each service's nginx sidecar requests a cert at startup, valid for 90 days. The identity is carried in a **URI SAN holding the SPIFFE Identifier** — `URI:spiffe://sportlegion.internal/service/{service}` — which is what the peer validates. DNS SANs (`sportlegion-{service}.internal`, `sportlegion-{service}-{host-id}.internal`) and `CN=sportlegion-{service}.internal` remain for hostname verification by tooling that predates URI-SAN support; they are not the authorisation identity. The SPIFFE ID in the certificate and the `sub` claim in the JWT must match — a mismatch is a hard reject, not a warning, and is the check that stops a service from presenting one identity at the transport and another at the application layer.
- **Auto-rotation**: Vault Agent renews certs at 60-day mark, ensuring no expired certs in production
- **Revocation**: CRLs published by Vault, fetched by nginx every hour; emergency revocation (CRL push) supported via signal to nginx

### nginx mTLS configuration per sidecar

Each nginx sidecar is configured with:
- Its own service certificate + private key (mounted by Vault Agent)
- The internal CA bundle for verifying peer certificates
- `ssl_verify_client on` and `ssl_verify_depth 2` for incoming connections from other sidecars
- `proxy_ssl_certificate` and `proxy_ssl_certificate_key` for outgoing connections to other sidecars

A request flow between hosts:

1. App on host A calls `https://sportlegion-booking.internal:443/v1/users/123` via configured upstream
2. App's nginx sidecar (host A) presents its cert (`sportlegion-{caller}.internal`) over TLS
3. Booking's nginx sidecar (host B) verifies the presented cert against the internal CA, extracts the SAN, validates it matches expected pattern
4. Booking nginx terminates TLS, forwards plaintext over unix socket to booking Uvicorn
5. Booking middleware reads the JWT from `Authorization: Bearer ...` header (added by caller), validates, applies scope check, processes request
6. Response flows back through both nginxes

### Same-host loop (no mTLS optionally)

Within a single host, traffic between sidecars goes through localhost. Two patterns:

- **Strict**: even same-host traffic uses mTLS for uniformity. Slight CPU overhead, no special-case code.
- **Optimised**: same-host traffic skips TLS by routing over a dedicated unix socket per sidecar pair, with mTLS only between hosts.

Here, **strict mTLS even same-host** is chosen — uniform configuration, no edge cases. The overhead is negligible.

### Bootstrap problem

The chicken-and-egg: services need certificates to talk to Vault, but Vault issues certificates. Resolved via:

- **First-time provisioning**: Vault is bootstrapped via auto-unseal (Transit seal against the separate seal-Vault instance per [ADR-0077](0077-secrets-management-vault.md)) and serves on a stable IP via Cloudflare Tunnel. Services initially connect to Vault via that path with their AppRole credentials (no client cert needed for AppRole login).
- **After initial token**: service receives its first cert from Vault, subsequently uses cert-based mTLS for all calls
- **Cert renewal**: Vault Agent uses existing valid cert to authenticate the renewal request

A service that loses its valid cert (corruption, host rebuild) re-bootstraps via AppRole.

### Failure modes and incident response

- **Cert expired** → nginx rejects connection with TLS handshake failure. Caller observes "service unreachable". Remediated by Vault Agent renewing; if Agent is broken, runbook'd manual cert renewal.
- **JWT signing key rotated** → tokens signed with old key remain valid for 7 days; new tokens signed with new key. Verifier accepts both during overlap. After 7 days, old tokens reject — short token lifetime ensures all in-flight tokens have rotated naturally.
- **CA compromise** → revoke all certs, regenerate CA, reissue all certs. Documented in incident-response runbook. Estimated downtime: 30 minutes during chaos drill rehearsal.

## Consequences

**Easier:**

- **Identity layer is real, not implicit.** Each service has a verifiable identity that other services can authenticate. "Who called us?" has a JWT-claim answer, not a guess from source IP.
- **Least-privilege enforced at scope level.** A compromised service can do only what its scopes permit. Compromise of search does not yield write access to booking.
- **mTLS prevents injection attacks at the transport.** A pod that's not in the trust bundle (random VM, accidentally deployed test service, attacker pivot) cannot even open a TLS connection to other sidecars.
- **Consistent middleware story.** Auth middleware handles user and service tokens uniformly; endpoints just declare what subject types they accept.
- **Audit answers concrete questions.** "Did warehouse read user-PII this week?" → yes/no with timestamps and request IDs. Service-scope audit at the application layer + mTLS log at the transport layer.

**Harder:**

- **Token lifetime tuning.** 5-minute tokens reduce blast radius but increase Vault load (each service mints tokens regularly). Vault Agent caches, so per-call overhead is zero; per-service-restart overhead is small.
- **Scope curation discipline.** Each new endpoint requires a scope decision: which services can call it, with what scope. Captured in OpenAPI spec extensions; reviewed in PR.
- **Cert rotation must be reliable.** A bug in Vault Agent that doesn't renew is a delayed outage (cert expires in days). Mitigated by alerts on cert age and expiry timestamps in metrics.
- **Bootstrap path requires care.** First-time service provisioning is a documented runbook; careless bootstrap can lock out a service (no cert, no token).
- **Internal CA is a high-value target.** CA compromise is the worst-case incident. Vault audit logging + CA-key never leaving Vault + emergency revocation drill are mandatory mitigations.
- **Observability needs both layers.** mTLS handshake failures are a different category from JWT validation failures; logs and metrics distinguish.

## Alternatives considered

### Shared service-token (single secret token used by all services for all calls)

A single hardcoded `X-Service-Token` header that any service uses to call any other. Decision rejected — this is the "shared secret" anti-pattern from [ADR-0002](0002-service-boundaries.md). Compromise of any service yields the token and full-access to all internal APIs.

### mTLS only, no application-layer JWT

Identify services by their certificate, no JWT. Decision rejected because:

- Authorisation logic ("can this service read user PII?") is harder to express in cert metadata than in JWT claims
- Cert revocation is heavyweight (CRL distribution); JWT revocation is short-TTL (5 min)
- Applications shouldn't introspect TLS certs to make scope decisions; that mixes layers

mTLS for transport, JWT for identity is the canonical separation.

### JWT only, no mTLS

JWT carries identity, but transport is plain TLS (Cloudflare-to-origin). Decision rejected because:

- A pod that should not be calling our APIs at all (rogue service, test pod, attacker) needs no TLS-level barrier to attempt — just needs to forge a JWT
- Forging a JWT requires Vault compromise, but if Vault is reachable from a rogue pod, the pod has too much access already
- mTLS provides cryptographic identity at L4/L5; a rogue pod cannot even open a connection. Defence-in-depth.

### Service mesh (Istio / Linkerd) handling all of this transparently

A service mesh handles mTLS automatically and integrates with SPIFFE/SPIRE for identity. Decision rejected per [ADR-0081](0081-service-mesh-not-adopted.md) — service mesh is overkill at SportLegion's scale and bare-host deployment. The mTLS + JWT pattern in this ADR provides 80% of the mesh's auth benefit without the operational tax.

### SPIRE as the identity-issuing platform

SPIFFE is two separable things: a **naming specification** (the `spiffe://trust-domain/path` Identifier and its SVID document formats) and **SPIRE**, the reference implementation that performs workload attestation and issues those documents.

This ADR **adopts the naming half and rejects SPIRE**. Service subjects and certificate SANs are SPIFFE Identifiers in the `sportlegion.internal` trust domain; the issuer stays Vault. That combination is deliberate: the naming convention costs nothing but a string format and buys a standard, unambiguous identity that a future migration can carry over unchanged, whereas SPIRE would add a second attestation platform alongside the Vault AppRole flow that already works — two sources of truth for "who is this workload."

SPIRE becomes worth revisiting if workloads land somewhere Vault AppRole cannot reach them cleanly (multi-cloud, a second cluster, or nodes whose identity must be attested by hardware rather than a mounted RoleID). Neither applies to three peer hosts under one operator.

### OAuth 2.0 client credentials flow

Each service is an OAuth client; uses `client_credentials` grant to obtain access tokens from a central authorisation server. Decision rejected because:

- We do not have a separate authorisation server; Vault plays that role
- OAuth client_credentials is essentially this design with different terminology
- Adding an OAuth server is incremental complexity for marginal benefit

The Vault-issued JWT with custom claims is functionally equivalent and reuses existing infrastructure.
