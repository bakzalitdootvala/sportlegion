# 0111. Zero-trust security posture — current architecture (not aspirational)

- **Status:** Accepted
- **Date:** 2026-05-19
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-19 — Accepted (formalises the existing zero-trust controls already designed across ADR-0014 / 0073-0080 / 0089 / 0098-0100; introduces the missing pieces — SPIFFE-compliant workload identity naming, standalone OPA for AuthorizationPolicy enforcement, explicit YAML-defined policies — to close the remaining gaps; the posture is **in force as of this ADR**, not a roadmap).

## Context

The platform's security architecture, accumulated across multiple ADRs, materially conforms to the **zero-trust** model:

- *Network location ≠ trust* — services authenticate every request, not the connection
- *Verify explicitly* — every API call carries a JWT verified at the receiver
- *Least privilege* — Vault dynamic credentials, RLS at database, scoped service tokens
- *Assume breach* — defence in depth across application, network, and storage layers
- *Encrypt everywhere* — mTLS between services, WireGuard between hosts, encryption at rest

Up to this point, **zero-trust was implicit**: each contributing ADR addresses one slice (mTLS, RLS, dynamic creds, etc.) but no single document declares "this is our zero-trust posture, and here is what's currently true". Three operational consequences follow from that gap:

1. **Auditability** — a compliance reviewer cannot answer "are you zero-trust?" by reading one document
2. **Onboarding** — a new contributor cannot grasp the security model without reading 12 ADRs
3. **Drift** — without an explicit anchor, future ADRs may erode the posture without anyone noticing

This ADR closes the gap. It does **not** describe a future state. It documents what is **currently in force**, then declares the missing pieces (SPIFFE-naming, OPA, explicit AuthorizationPolicy YAML) as **part of this ADR's scope** — they ship alongside this ADR, not in some later phase.

## Decision

**The platform implements zero-trust as a load-bearing security model. The existing ADRs that contribute to it are inventoried below. The three remaining gaps — SPIFFE-compliant workload identity naming, OPA-evaluated AuthorizationPolicy YAML, and continuous authorisation via short-TTL JWTs — are introduced in this ADR's scope and are in force from acceptance of this ADR.**

### What is already in force from earlier ADRs

#### Network layer

| Control | Source | What it provides |
|---|---|---|
| **WireGuard mesh** with per-peer keys + PSKs | [ADR-0089](0089-wireguard-mesh-network.md) | Encrypted L3 overlay between hosts; no implicit trust by network location at IP layer |
| **Cross-region async replication only** | [ADR-0088](0088-synchronous-replication-postgres.md) | Sync replication never crosses public WAN |
| **Cloudflare edge with WAF** | [ADR-0076](0076-edge-architecture-nginx-sidecar.md) | All ingress traffic inspected before reaching origin |

#### Identity & authentication layer

| Control | Source | What it provides |
|---|---|---|
| **JWT short-lived access + rotating refresh** for users | [ADR-0014](0014-auth-jwt-rotation.md) | User identity verified on every request; refresh-token blocklist |
| **Service-to-service JWT identity** (`sub=spiffe://sportlegion.internal/service/{name}`) | [ADR-0080](0080-service-to-service-auth.md) | Cryptographic service identity — no "trusted internal network" assumption |
| **mTLS between services** via Vault PKI | [ADR-0080](0080-service-to-service-auth.md) | Mutual cryptographic authentication on every connection |
| **Vault PKI auto-rotation** of certificates | [ADR-0077](0077-secrets-management-vault.md) | Short-lived certs (~24h TTL); rotation on schedule |
| **Vault dynamic database credentials** | [ADR-0072](0072-database-per-service.md), [ADR-0077](0077-secrets-management-vault.md) | Per-service short-lived DB roles; no shared static passwords |
| **Vault for all secrets** | [ADR-0077](0077-secrets-management-vault.md) | No secrets in env files in production; AppRole + Vault Agent |
| **18+ universal age gate** | [ADR-0097](0097-universal-18-plus-age-gate.md) | Eliminates children's-data attack surface entirely |

#### Application layer

| Control | Source | What it provides |
|---|---|---|
| **Tenant_id on every business row + RLS** | [ADR-0073](0073-multi-tenancy-organization.md), [ADR-0075](0075-row-level-security.md) | Database-layer enforcement that a tenant query cannot return another tenant's data even if app code is compromised |
| **Soft-delete + GDPR-erasure as separate paths** | [ADR-0074](0074-soft-delete-pattern.md) | Deletion auditable, reversible during grace, irreversible after |
| **Idempotent operations** with SHA-256 keys | [ADR-0005](0005-idempotency-via-sha256-keys.md) | Replayed requests are no-ops, not duplicate writes |
| **Webhook HMAC verification** | [ADR-0093](0093-india-payment-providers.md), [ADR-0094](0094-whatsapp-business-api-bsp.md) | Inbound webhooks cannot be spoofed |
| **PII redaction before LLM egress** via Microsoft Presidio | [ADR-0100](0100-pii-redaction-presidio.md) | Assume-breach posture toward external LLM providers |
| **Tool-calling scope discipline** | [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) | AI assistant cannot escalate outside its scoped tools |

#### Audit layer

| Control | Source | What it provides |
|---|---|---|
| **Audit log on every privileged action** | [ADR-0011](0011-interaction-log-vs-audit-log.md) | Tamper-evident trail of who did what when |
| **Log payload sanitisation** | [ADR-0012](0012-log-payload-sanitisation.md) | PII does not leak into logs |
| **DPDP SDF-ready data-access audit** | [ADR-0098](0098-dpdp-act-compliance-posture.md) | Per-read trail of `(actor, target, fields, purpose)` |
| **AI inference audit log** | [ADR-0100](0100-pii-redaction-presidio.md) | Per-call trail of redaction events for algorithmic accountability |
| **Multi-jurisdiction breach response** | [ADR-0099](0099-multi-jurisdiction-breach-response.md) | Parallel CERT-In/DPDP/GDPR/CISA pipelines from one incident classification |

### What this ADR adds (the previously-implicit pieces, now explicit and in force)

#### 1. SPIFFE-compliant workload identity naming

Vault PKI continues to issue mTLS certificates (per [ADR-0080](0080-service-to-service-auth.md)), but the certificate **subject** and JWT **`sub` claim** now follow the **SPIFFE Identifier** convention:

```
spiffe://sportlegion.internal/service/{service-name}
spiffe://sportlegion.internal/service/sportlegion-booking
spiffe://sportlegion.internal/service/sportlegion-marketing
spiffe://sportlegion.internal/host/{host-name}/{service-name}  // for host-scoped variants
```

Trust domain: `sportlegion.internal`. This is a **naming convention update** to existing Vault-issued identities, not a new control plane (we do not adopt SPIRE — Vault Database/PKI engines remain the issuer). Benefits: standards-aligned identity that maps to industry tooling (Linkerd / Istio / Envoy can consume SPIFFE IDs) without committing to those tools today.

Certificate SANs include the SPIFFE URI as `URI` SAN per spec. JWT `sub` claim contains the SPIFFE URI. Verification middleware extracts the workload identity from either source.

#### 2. OPA (Open Policy Agent) for AuthorizationPolicy enforcement

**Open Policy Agent** runs as a **standalone sidecar** (one OPA per service host, not a service-mesh sidecar) evaluating **declarative policies** written in **Rego**.

Architectural placement:

```
[Service request received]
    ↓
[Auth middleware]  validates JWT + extracts SPIFFE identity + tenant_id
    ↓
[OPA query]  HTTP call to local OPA: "can this caller reach this resource?"
    ↓        with input: {caller_identity, target_path, method, tenant_id, claims}
    ↓
[OPA response]  {allow: true|false, reason: "..."}
    ↓
[Service business logic]  proceeds or returns 403
```

Policies live in `ops/security/policies/*.rego`, version-controlled, code-reviewed like any other contract.

Example policy structure:

```rego
package sportlegion.authz

# default deny
default allow = false

# Booking service can call payments
allow {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-booking"
    input.target_service == "sportlegion-payments"
    input.method in {"POST"}
    input.path == "/api/v1/charges"
}

# Marketing can read warehouse marts (read-only)
allow {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-marketing"
    input.target_service == "sportlegion-warehouse"
    input.method in {"GET"}
    startswith(input.path, "/api/v1/marts/")
}

# All else denied; reason captured for audit
```

Benefits over implicit JWT scope checks: **policies are auditable as YAML/Rego artefacts**, **changes are reviewed independently of service code**, **bulk policy queries** ("who can call payments charge endpoint?") are trivial.

Operational notes:

- OPA bundle distribution via Vault: policies signed in Vault, OPA sidecars pull bundles every 60s
- **Policy decisions logged** to the structured log pipeline (per [ADR-0110](0110-log-storage-loki-clickhouse.md)) — enables forensic trace of every authz decision
- **Default deny** — missing policy = denied request
- **Fail-closed** — OPA unreachable = request rejected (not "skip authz check")

#### 3. Continuous authorisation via short-TTL JWTs

Service-to-service JWTs issued by Vault have a **5-minute TTL** ([ADR-0080](0080-service-to-service-auth.md)). The Vault Agent template auto-renews ahead of expiry. Implication:

- A compromised service token grants attacker access for at most 5 minutes before refresh requires re-authentication
- Token-replay window is small enough that revocation lag is negligible
- Refresh failure (e.g. Vault unreachable) takes the service offline — fail-closed correctly

User-facing access tokens remain at 15 minutes per [ADR-0014](0014-auth-jwt-rotation.md) — UX cost of more frequent refreshes outweighs the marginal security gain there.

#### 4. Microsegmentation at host firewall layer

Cross-references [ADR-0112](0112-host-hardening-firewall-docker.md). nftables on each host enforces **per-port + per-source-IP allow-lists**:

- WireGuard peer X can reach Postgres `5432` only on Postgres-cluster member IPs, not on every WireGuard peer
- WireGuard peer X can reach RabbitMQ `5672, 25672, 4369` only on RabbitMQ cluster IPs
- HAProxy DB-front `5000/5001` reachable only from local app workers
- Public exposure restricted to `443` (Cloudflare-pinned source IPs only)

This means even on the WireGuard overlay, services cannot speak to internal protocols outside their declared dependency graph.

#### 5. Bastion-only production access

For human operators (not service-to-service):

- **Direct SSH to production hosts is disabled** — `sshd` listens only on WireGuard interface (10.0.0.X), not public
- **Production access via Tailscale SSH or Teleport-style bastion** — short-lived MFA-validated session; every command recorded
- **Audit trail** of every operator command piped to immutable WORM (object storage)
- Local-dev `.env` and dev clusters unaffected

This complements the host firewall control above.

### What zero-trust does not promise

- **Defence against insider threat** with full DPO + admin access — auditing helps but cannot prevent
- **Defence against supply-chain compromise** of dependencies — separate concern (per [ADR-0037](0037-dependency-security-and-sbom.md): SBOM, dependency scanning)
- **Defence against AI-prompt-injection extraction of LLM provider data** — separate concern (per [ADR-0026](0026-tool-calling-scope-and-injection-defense.md), [ADR-0029](0029-ai-security-posture.md), [ADR-0100](0100-pii-redaction-presidio.md))

Each of these is addressed by other ADRs; they are explicitly listed here so the reader knows what zero-trust does and does not cover.

### How this is verifiable

- **`ops/security/policies/*.rego`** — every authorisation rule visible
- **Vault audit log** — every credential issuance + JWT mint recorded
- **OPA decision log** — every authorisation decision recorded with reason
- **Tabletop exercise quarterly** (per [ADR-0099](0099-multi-jurisdiction-breach-response.md)) — exercises include "compromised service" scenario
- **Annual third-party audit** when DPDP SDF activates per [ADR-0098](0098-dpdp-act-compliance-posture.md)

## Consequences

**Easier:**

- **Single document** for any auditor / contributor to grasp the security posture
- **Policy changes are reviewable independently** of service code (OPA Rego files in PRs)
- **Compromised service has 5-min blast radius** before token refresh required
- **Industry-standard SPIFFE naming** future-proofs for service mesh adoption if ever justified
- **Microsegmentation prevents lateral movement** from one compromised service to all others
- **Bastion-only production access** ends the "ssh-as-root with key" attack surface

**Harder:**

- **OPA latency overhead** ~1-2ms per request (sidecar HTTP call) — acceptable for non-hot-path endpoints; cached decision for repeat queries
- **OPA sidecar to operate** — one more component on each host; mitigated by simple operational profile (single binary, stateless, policy-pulled-from-Vault)
- **Frequent token refresh** (5-min TTL) means more Vault load — mitigated by Vault Agent local caching
- **Bastion access pattern** changes operator workflow — initial friction, settles into habit

## Alternatives considered

### Adopt full service mesh (Istio / Linkerd / Cilium)

Decision rejected by [ADR-0081](0081-service-mesh-not-adopted.md). Service mesh provides equivalent zero-trust controls but with substantial operational complexity (control plane, sidecar lifecycle, mesh upgrades, debugging mesh-injected behaviour). The Vault PKI + JWT + OPA combination achieves the same outcomes at a fraction of the operational surface for our 9-service / 3-host scale.

### Skip OPA, keep implicit JWT scope checks in code

Decision rejected — implicit checks are not auditable as artefacts. A compliance reviewer cannot read "what's allowed?" from code that varies per service. OPA centralises this concern.

### Adopt SPIRE (the SPIFFE reference implementation)

Decision rejected — SPIRE adds a control plane (SPIRE Server + Agent) duplicating what Vault PKI already provides. SPIFFE-compliant naming on Vault-issued certs gives us the standards-alignment benefit without the operational duplication.

### Longer JWT TTL (15+ min for service-to-service)

Decision rejected — 5-min TTL is the right balance between Vault load and blast-radius reduction for service-to-service. User-facing tokens stay at 15 min for UX reasons.

### Skip bastion, allow direct SSH from corporate IPs

Decision rejected — IP-based trust violates the zero-trust premise. Bastion + MFA + session recording is the correct posture.

## See also

Inventoried above (ADRs 0011, 0012, 0014, 0026, 0029, 0037, 0072-0080, 0088, 0089, 0093-0100). Plus:

- [ADR-0110](0110-log-storage-loki-clickhouse.md) — OPA decision logs land here
- [ADR-0112](0112-host-hardening-firewall-docker.md) — microsegmentation layer that complements OPA at network level
- [ADR-0113](0113-multi-layer-ddos-protection.md) — DDoS protection as part of the assume-breach posture
