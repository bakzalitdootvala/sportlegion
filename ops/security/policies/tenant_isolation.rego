# =============================================================================
# Tenant isolation — enforce per-tenant scoping at OPA layer
# Per ADR-0073, ADR-0075, ADR-0111
# =============================================================================

package sportlegion.authz.tenant_isolation

default allow := false

# -----------------------------------------------------------------------------
# Same-tenant access — caller's tenant_id must match resource's tenant_id
# -----------------------------------------------------------------------------
allow if {
    input.caller_tenant_id != ""
    input.resource_tenant_id != ""
    input.caller_tenant_id == input.resource_tenant_id
}

# -----------------------------------------------------------------------------
# Cross-tenant access — only platform_admin or DPO
# -----------------------------------------------------------------------------
allow if {
    "platform_admin" in input.claims.roles
}

allow if {
    "dpo" in input.claims.roles
    input.purpose == "compliance_audit"
}

# -----------------------------------------------------------------------------
# Service-identity access — service operates on behalf of tenant
# Service must declare which tenant it's operating on; OPA validates consistency
# -----------------------------------------------------------------------------
allow if {
    startswith(input.caller, "spiffe://sportlegion.internal/service/")
    input.declared_tenant_id != ""
    input.resource_tenant_id == input.declared_tenant_id
}
