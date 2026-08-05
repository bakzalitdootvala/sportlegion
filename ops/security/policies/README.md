# OPA AuthorizationPolicy

> Open Policy Agent policies — declarative service-to-service authorization rules. Per [ADR-0111](../../../docs/adr/0111-zero-trust-security-posture.md).

## How OPA fits in the architecture

Each host runs an OPA sidecar (single binary, stateless). Application services consult local OPA at every request boundary:

```text
[Service receives request with JWT]
    ↓
[Auth middleware]  validates JWT, extracts SPIFFE identity + tenant_id
    ↓
[OPA query]  POST http://localhost:8181/v1/data/sportlegion/authz/allow
             with input: {caller, target_service, method, path, tenant_id, claims}
    ↓
[OPA response]  {result: {allow: true|false, reason: "..."}}
    ↓
[Service]  proceeds or returns 403
```

**Default deny.** Missing policy = denied. `allow` must be true to proceed.

## Policy distribution

Policies are bundled and pushed via Vault — OPA sidecars pull bundles every 60s. Updates flow without service restart.

## Files

| File | Purpose |
|---|---|
| `service_to_service.rego` | Inter-service authorization rules |
| `tenant_isolation.rego` | Tenant-scoped resource access |
| `dpo_audit.rego` | DPO read access across services |
| `admin_actions.rego` | Staff / platform_admin operations |
| `webhook_origins.rego` | Webhook source validation |

## Testing

`opa test ops/security/policies/` runs all `*_test.rego` files. PR cannot merge if policy tests fail.
