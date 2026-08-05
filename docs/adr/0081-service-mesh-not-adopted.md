# 0081. Service mesh — deliberately not adopted

- **Status:** Accepted
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Accepted (this ADR documents a decision that is in force *now* — what we deliberately do not adopt; non-adoption applies the moment the ADR lands).

## Context

The nine-service decomposition in [ADR-0071](0071-service-decomposition-nine-services.md) is the threshold at which "do we need a service mesh?" becomes a legitimate question. The mesh products of 2026 — Istio, Linkerd, Cilium Service Mesh, Consul Connect — promise to handle the cross-cutting concerns of distributed systems uniformly: mTLS between services, identity via SPIFFE/SPIRE, traffic shifting for canary releases, retries and circuit breakers as platform features rather than application code, mesh-wide observability with no application changes.

These benefits are real, and at sufficient scale and team size they are decisive. The question for SportLegion is whether the current scale, team size, and deployment model justify the mesh's operational tax. This ADR is the deliberate decision to **not adopt** a service mesh at this stage — and to document precisely under what conditions that decision should be revisited.

The pattern matches [ADR-0055](0055-no-crewai-no-autogen.md) (no multi-agent orchestration framework) and [ADR-0070](0070-inter-service-contracts-openapi.md) (no gRPC / GraphQL / tRPC / ConnectRPC). Each documents a decision *to not adopt* a category of tool, with explicit reasoning for now and explicit re-evaluation criteria for later. Such "anti-ADRs" are valuable: they signal awareness of available options and conscious restraint, not ignorance.

## Decision

**SportLegion does not adopt a service mesh.** mTLS between services, service identity, retries, circuit breakers, and inter-service observability are achieved through application-layer and infrastructure-layer mechanisms that do not require mesh-control-plane installation.

The mechanisms substituting for mesh capabilities:

- **mTLS** → Vault PKI + cert-manager-style auto-rotation, applied at nginx sidecars per [ADR-0076](0076-edge-architecture-nginx-sidecar.md) and [ADR-0080](0080-service-to-service-auth.md)
- **Service identity** → JWT issued by Vault with a SPIFFE Identifier as `sub` per [ADR-0080](0080-service-to-service-auth.md)
- **Authorisation** → JWT scopes evaluated by application middleware, not L7 mesh policy
- **Retries** → application-layer using `tenacity` library per [ADR-0006](0006-fail-open-for-auxiliary-systems.md), retry policies configured per call site
- **Circuit breakers** → application-layer using `pybreaker` per [ADR-0006](0006-fail-open-for-auxiliary-systems.md)
- **Observability** → OpenTelemetry SDK in each service per [ADR-0018](0018-opentelemetry-collector.md), trace propagation via W3C Trace Context headers
- **Traffic shifting / canary** → Cloudflare Load Balancer health checks + per-host weights per [ADR-0031](0031-active-active-application-deployment.md); plus feature flags via Unleash per [ADR-0034](0034-feature-flags-progressive-delivery.md) for application-level rollout control
- **Service discovery** → static configuration via DNS + Vault-managed endpoint config; not dynamic mesh discovery

This combination delivers what a system at this scale actually needs without the mesh's control plane.

### Reasons against service mesh adoption now

**1. Bare-host deployment, not Kubernetes.**

[ADR-0031](0031-active-active-application-deployment.md) commits to a three-host bare-metal deployment. Service mesh products are heavily Kubernetes-native — sidecar injection via admission controllers, traffic redirection via iptables on pod-network namespaces, control plane via Custom Resources. On bare hosts, every mesh feature requires significantly more configuration:

- Istio on bare hosts is supported but second-class — sidecar injection is manual, traffic redirection requires per-host iptables rules, the experience is "K8s-shaped on a non-K8s system"
- Linkerd has a "no-K8s" mode but it is documented as "not the primary supported deployment"
- Consul Connect supports VMs / bare metal natively but its mesh maturity lags Istio/Linkerd

The cost-to-value ratio of running a K8s-native tool on bare hosts is poor.

**2. Nine services is below the mesh-ROI threshold.**

The literature consensus on when a mesh becomes worthwhile sits around 15-30 services with frequent inter-service calls. Nine services with mostly async-event-bus communication (per [ADR-0078](0078-inter-service-event-taxonomy.md), [ADR-0079](0079-rabbitmq-topology.md)) and only a handful of synchronous HTTP routes between them generate dramatically less inter-service traffic than the mesh's value proposition assumes.

The synchronous inter-service routes in SportLegion (per [ADR-0071](0071-service-decomposition-nine-services.md) inventory):

- bot → booking, ai
- ai → booking
- payments → booking
- search → booking (occasional reconciliation)
- notifications → booking (assemble notification context)
- realtime → booking (initial state on connect)
- warehouse → none (all reads via CDC events)

Maybe 50-200 RPS of cross-service calls in total at the reference deployment's scale. Mesh overhead (sidecar latency, control-plane coordination) is amortised badly at this volume.

**3. Single-developer operational reality.**

Service mesh is operationally expensive even when it works perfectly. Istio control plane requires expertise; Linkerd is simpler but still demands ongoing care (upgrade compatibility, certificate rotation, telemetry tuning). For a single-maintainer platform, every operational hour spent on mesh upgrades is an hour not spent on the actual product.

The math: mesh saves time on application code (don't write retry loops manually) but adds time on platform code (keep mesh healthy). At nine services and one developer, the platform-code side dominates.

**4. The substitute mechanisms are sufficient.**

Each mesh capability has a non-mesh alternative that is "good enough" at this scale:

| Mesh promise | Non-mesh alternative | Comparable? |
|---|---|---|
| Automatic mTLS between services | nginx sidecars + Vault PKI auto-rotation per [ADR-0080](0080-service-to-service-auth.md) | Yes — cert handling is the same; only "automatic" part differs (mesh injects cert into sidecar; we mount via Vault Agent) |
| Service identity via SPIFFE | JWT carrying a SPIFFE Identifier as `sub`, issued by Vault per [ADR-0080](0080-service-to-service-auth.md) | Yes — we adopt the SPIFFE *naming* without SPIRE as the issuing platform |
| Retries / circuit breakers as platform | `tenacity` + `pybreaker` in application code | Yes — slightly more code per call site, but more visible and tunable |
| Observability (traces, metrics) | OpenTelemetry SDK per [ADR-0018](0018-opentelemetry-collector.md) | Yes — OTel auto-instrumentation gives equivalent visibility |
| Traffic shifting for canary | Cloudflare LB weights + Unleash flags | Approximately — coarser-grained, but sufficient at the reference deployment's scale |
| Authorisation policy at L7 | JWT scopes in application middleware | Yes — application is the right place for business-meaningful authorisation anyway |

The 80% of mesh value is achievable without mesh; the missing 20% is mesh-specific features (e.g. transparent canary at the request level, rich observability of L7 policy decisions) that are not blocking at the reference deployment's scale.

### Re-evaluation criteria — when to revisit

This decision is **not** "service mesh is bad" — it is "service mesh is wrong **now**". The decision should be revisited when **any** of:

1. **Migration to Kubernetes happens.** On Kubernetes, Istio / Linkerd are first-class citizens; the operational tax drops dramatically. If SportLegion ever migrates from bare hosts to K8s, mesh becomes a much more reasonable choice. This is the most likely re-evaluation trigger.

2. **Service count exceeds 15.** If decomposition continues and the system grows to 15+ services with frequent sync calls between them, the mesh's connection-pool management, retries, and observability scale better than per-service application code.

3. **Compliance demands transparent mTLS audit.** Some regulated environments (PCI Level 1, healthcare) require auditable proof that all inter-service traffic is encrypted with verified identity. Mesh provides this transparently; the application-layer alternative is harder to attest.

4. **Multi-cluster or multi-cloud topology.** SPIFFE/SPIRE federation across clusters is a service-mesh strength. If SportLegion ever runs across multiple Kubernetes clusters or multiple cloud providers, mesh-level identity becomes valuable.

5. **The cost of writing retry/circuit-breaker code in every service exceeds the cost of running mesh.** Approximate signal: > 30% of application code is retry/timeout/circuit-breaker boilerplate. Today this is < 5%.

If none of these triggers fire, this decision stands.

### Linkerd-first if mesh is adopted

If a future decision adopts a mesh, **Linkerd** is the default candidate over Istio. Reasons:

- Operationally simpler, written in Rust (small footprint, no Java sidecar)
- Smaller scope (does not try to be an everything-platform like Istio)
- The features SportLegion would need (mTLS, observability, retries) are Linkerd's core; the features SportLegion would not need (advanced traffic-shaping, multi-cluster, AuthorizationPolicy CRDs) are Linkerd's optional extras
- Migration story from non-mesh to Linkerd is well-documented

Cilium Service Mesh is a strong alternative if the deployment is on Kubernetes with Cilium CNI already adopted. Istio is rejected by default — its operational cost is outsized for what SportLegion needs.

### Documentation discipline

[docs/runbooks/](../runbooks/) includes a runbook entry: "Why we don't have a service mesh, and what we do instead". This is the operator-facing documentation linking each mesh-substitute mechanism to its ADR. New team members reading "we don't use Istio?" find the answer in one place rather than discovering it through code archaeology.

## Consequences

**Easier:**

- **Lower operational footprint.** No mesh control plane to upgrade quarterly. No sidecar resource overhead. No mesh-config-per-namespace files to maintain.
- **No K8s dependency forced.** The bare-host deployment in [ADR-0031](0031-active-active-application-deployment.md) is consistent with this decision; mesh adoption would have pressured toward K8s migration.
- **Application-layer concerns stay visible.** Retry policies, circuit-breaker thresholds, timeout values are in application code — visible during code review, tuneable per call site, debuggable with regular tools.
- **Substitute mechanisms reuse existing infrastructure.** Vault is already in [ADR-0077](0077-secrets-management-vault.md) for secrets; reusing it for PKI is incremental. OpenTelemetry is already in [ADR-0018](0018-opentelemetry-collector.md) for observability; no new tool needed.
- **The non-adoption is documented with triggers.** "Not now, and here is exactly what would change the answer" leaves a decision a future maintainer can re-open on evidence instead of re-litigating from scratch.

**Harder:**

- **Boilerplate per service.** Each service writes its own retry / circuit-breaker / timeout configuration. Mitigated by a shared `sportlegion_resilience` Python package consumed by every service.
- **mTLS configuration is per-sidecar.** nginx config in each sidecar references certs from Vault. Eight configs, eight cert renewal flows. Mitigated by IaC templates.
- **No transparent canary at the request level.** Cloudflare LB shifts traffic at the host level; finer-grained canary (5% of requests to new version) would need feature flags or a custom router. Acceptable at the reference deployment's scale.
- **L7 authorisation policy is in code, not declarative.** Adding a "block all writes from search to booking" rule means a code change, not a YAML file. Mesh adoption would shift this to declarative. Trade-off accepted.
- **Cross-cluster federation requires custom design.** When SportLegion needs cross-cluster identity (e.g. multi-region with different identity domains), the JWT-via-Vault approach needs federation logic. Mesh would provide this transparently. Captured as a re-evaluation trigger.

## Alternatives considered

### Adopt Linkerd now

Linkerd-on-bare-hosts via the multicluster manual setup. Decision rejected on the grounds in the Reasons-against section above. Linkerd remains the default if mesh is adopted in the future.

### Adopt Istio now

Decision rejected — Istio's operational complexity is too high for a single-maintainer platform. Even with K8s, Istio ops is a non-trivial commitment.

### Adopt Cilium Service Mesh

Cilium is excellent for Kubernetes deployments using Cilium CNI. Without K8s, Cilium's value proposition is heavily diminished. Re-evaluation only if K8s migration happens with Cilium CNI.

### Use Consul Connect

Consul Connect is bare-metal-friendly. Decision rejected because:

- Adopting Consul adds a control-plane component
- Consul's identity story is weaker than the JWT-via-Vault approach we already have
- Vault already provides what Consul Connect would (secrets, PKI); Consul would duplicate

If we already had Consul for service discovery, this would shift; we don't, so it's incremental complexity.

### Half-mesh: mTLS only, no policy / observability features

Run a mesh in mTLS-only mode without enabling traffic-management or observability features. Decision rejected because the operational cost of running a mesh (control plane, sidecars, upgrades) is the same regardless of which features are enabled. If only mTLS is wanted, use the cheaper substitute (Vault PKI + nginx sidecars per [ADR-0080](0080-service-to-service-auth.md)).

### Wait until something forces the decision

Decision rejected because "wait and see" creates a vacuum that gets filled by ad-hoc decisions. A single-maintainer without explicit non-adoption would, when a problem surfaces, frantically install something — likely Istio because it's the most-known — and inherit its operational complexity at the worst time. Pre-deciding "no mesh, here's why, here are the substitutes, here are the re-evaluation triggers" prevents that scenario.
