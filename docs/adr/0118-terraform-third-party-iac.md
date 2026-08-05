# 0118. Terraform for third-party infrastructure-as-code

- **Status:** Proposed
- **Date:** 2026-05-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-26 — Proposed (formalises the Terraform scope mentioned in `docs/stack.md` as "planned" — confirms what Terraform manages, what it does not, why VPS provisioning stays manual, and the directory structure for `ops/terraform/`).

## Context

The platform's stack-doc (`docs/stack.md` section 14) lists Terraform as "planned" for infrastructure provisioning. That mention is too thin — it does not address:

- **What infrastructure** Terraform actually provisions — a `hostinger/hostinger` provider *does* exist in the Terraform Registry (first published April 2025), but it is community-tier and still on the 0.1.x line; is adopting it worth it for three hosts?
- **What configuration** Terraform manages outside VPS provisioning (Cloudflare WAF rules, Backblaze B2 buckets with Object Lock per [ADR-0110](0110-log-storage-loki-clickhouse.md), Grafana Cloud Loki orgs, Tailscale ACLs, GitHub repo settings)
- **How Terraform interacts with Ansible** ([ADR-0112](0112-host-hardening-firewall-docker.md) — Ansible handles host configuration; where's the boundary?)
- **State management** — local state file? Remote state backend? Encryption?
- **Secrets handling** — Terraform variables involving API tokens (Cloudflare, B2, Grafana Cloud) — Vault integration?
- **CI/CD integration** — `terraform plan` in PRs? `terraform apply` automated or gated?

This ADR closes those gaps and creates the `ops/terraform/` directory scaffold with initial configs.

## Decision

**Terraform is adopted for third-party-service config-as-code: Cloudflare, Backblaze B2, Grafana Cloud, Tailscale, GitHub. Hostinger VPS provisioning remains manual — not because a provider is missing, but because the one that exists (`hostinger/hostinger`, community-tier, 0.1.x) is too immature to be worth binding a one-off step to; Ansible handles host configuration. Terraform state lives in encrypted S3-compatible backend (Backblaze B2 itself) with state locking via DynamoDB-equivalent (Tigris or HCP Terraform free tier). API tokens consumed via `tfvars` rendered from Vault at plan-time; no static tokens in repo.**

### Scope: what Terraform manages

#### ✅ In scope (Terraform-managed)

| Service | Resources | Provider |
|---|---|---|
| **Cloudflare** | DNS records, WAF rules + custom rules, Page Rules, Origin certs, Pages projects, R2 buckets (if used), Turnstile site keys (per [ADR-0113](0113-multi-layer-ddos-protection.md)), Workers (when applicable), Tunnel configs | `cloudflare/cloudflare` |
| **Backblaze B2** | Buckets (`sportlegion-logs-archive`, `sportlegion-security-events` per [ADR-0110](0110-log-storage-loki-clickhouse.md)), Object Lock policies, lifecycle rules, application keys | `Backblaze/b2` |
| **Grafana Cloud** | Stack provisioning, Loki org config, API tokens, dashboards (declarative) | `grafana/grafana` |
| **Tailscale** | ACLs, device tags, DNS settings, OAuth clients, subnet routers config | `tailscale/tailscale` |
| **GitHub** | Repo settings, branch protection rules, CODEOWNERS-as-code, Actions secrets references (values from Vault), webhooks, deploy keys | `integrations/github` |

#### ❌ Out of scope (NOT Terraform-managed)

| Concern | Why excluded | Where managed |
|---|---|---|
| **Hostinger VPS** | `hostinger/hostinger` exists in the Terraform Registry (published April 2025) but is community-tier and still 0.1.x. The three hosts are created once in the project's lifetime, so an immature provider's breakage risk is not repaid by automating a one-time step. Reconsider at provider 1.x, or if hosts start being recreated often | Manual via Hostinger panel; documented in `docs/runbooks/host-provisioning.md` |
| **Host OS configuration** (firewall, sshd, sysctl, Docker daemon, fail2ban) | Ansible already handles this idiomatically per [ADR-0112](0112-host-hardening-firewall-docker.md) | `ops/host/ansible/playbook.yml` |
| **Application code deployment** | CI/CD concern, not infrastructure | GitHub Actions (planned) |
| **Database schema** | Alembic migrations per [ADR-0007](0007-migration-safety-policy.md), [ADR-0114](0114-database-schema-discipline.md) | Per-service alembic |
| **Vault policies / secrets** | Vault itself per [ADR-0077](0077-secrets-management-vault.md); avoiding circular dependency (Terraform reads Vault) | Vault HCL configs in `ops/vault/` (deferred) |
| **OPA policies** | Per [ADR-0111](0111-zero-trust-security-posture.md) — Rego files in `ops/security/policies/` | Already exists |
| **Kubernetes resources** | Not adopted (per [ADR-0081](0081-service-mesh-not-adopted.md) implication) | n/a |
| **Patroni / etcd / RabbitMQ cluster bootstrap** | Stateful cluster bring-up via Ansible roles (deferred to implementation phase) | Future Ansible roles |

### Boundary: Terraform vs Ansible vs manual

```
┌─────────────────────────────────────────────────────────┐
│  Manual                                                 │
│  └─ Hostinger VPS creation (provider too immature)      │
│     └─ Document in runbook                              │
└─────────────────────────────────────────────────────────┘
                      ↓ VPS exists
┌─────────────────────────────────────────────────────────┐
│  Ansible (per ADR-0112)                                 │
│  ├─ Host OS hardening (firewall, SSH, sysctl, Docker)   │
│  ├─ Service unit deployment (systemd units)             │
│  ├─ Stateful cluster bootstrap (Patroni, etcd, Vault)   │
│  └─ Application container deployment (compose stacks)   │
└─────────────────────────────────────────────────────────┘
                      ↓ host operational
┌─────────────────────────────────────────────────────────┐
│  Terraform (THIS ADR)                                   │
│  ├─ Cloudflare (DNS, WAF, certs, Tunnels)               │
│  ├─ Backblaze B2 (buckets, Object Lock)                 │
│  ├─ Grafana Cloud (Loki, dashboards)                    │
│  ├─ Tailscale (ACLs, device tags)                       │
│  └─ GitHub (repo settings, branch protection)           │
└─────────────────────────────────────────────────────────┘
```

Terraform managed third-party services are **independent of host bring-up** — they can be provisioned before, after, or in parallel with hosts. Most are **prerequisites** (Cloudflare DNS must exist before Origin Cert is useful; B2 bucket must exist before vector.dev can ship logs).

### Directory structure

```
ops/terraform/
├── README.md                          # entry point
├── versions.tf                        # provider version pins
├── backend.tf                         # B2-backed remote state config
├── variables.tf                       # input variable declarations
├── terraform.tfvars.example           # example with placeholders (committed)
├── terraform.tfvars                   # gitignored — real values from Vault
├── cloudflare/
│   ├── dns.tf                         # DNS records
│   ├── waf.tf                         # WAF rules per ADR-0113
│   ├── pages.tf                       # static-site Pages projects
│   ├── tunnels.tf                     # Cloudflare Tunnels for hidden services
│   └── origin_cert.tf                 # mTLS for Authenticated Origin Pulls
├── backblaze/
│   └── buckets.tf                     # log archive + security events buckets per ADR-0110
├── grafana/
│   ├── stack.tf                       # Grafana Cloud stack provisioning
│   └── loki.tf                        # Loki org + API key config
├── tailscale/
│   ├── acls.tf                        # ACL JSON-as-code
│   └── tags.tf                        # device tags / OAuth clients
├── github/
│   └── repo.tf                        # repo settings, branch protection
└── modules/
    └── cloudflare-zone/               # reusable per-tenant-domain module
```

### State management

**Remote state in Backblaze B2** (S3-compatible API):

```
backend "s3" {
    bucket                      = "sportlegion-tfstate"
    key                         = "production/terraform.tfstate"
    region                      = "us-west-002"
    endpoints                   = { s3 = "https://s3.us-west-002.backblazeb2.com" }
    skip_credentials_validation = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
    use_path_style              = true
}
```

State file:
- **Encrypted at rest** by B2 (AES-256, default)
- **Versioned** (B2 versioning enabled on bucket)
- **Object Lock** (compliance mode, 30-day retention) — same posture as log archive per [ADR-0110](0110-log-storage-loki-clickhouse.md)

State locking — using a separate lock bucket with a sentinel file (S3-style locking) — sufficient while applies are single-writer. **Deferred upgrade** to HCP Terraform free tier (5 users, includes proper state locking) if multi-operator workflow becomes needed.

### Secrets handling

API tokens for providers are **not** in repo. Loaded via `terraform.tfvars` rendered from Vault at plan-time:

```bash
# Vault Agent template renders ops/terraform/terraform.tfvars from Vault KV
vault agent -config=ops/terraform/vault-agent.hcl
# then:
cd ops/terraform && terraform plan
```

`terraform.tfvars` is **gitignored**. `terraform.tfvars.example` (committed) shows variable shape with placeholders.

Variable types in `variables.tf`:
- `cloudflare_api_token` (sensitive)
- `b2_application_key_id` (sensitive)
- `b2_application_key` (sensitive)
- `grafana_cloud_api_key` (sensitive)
- `tailscale_api_key` (sensitive)
- `github_token` (sensitive)

`sensitive = true` flag prevents accidental log emission.

### CI/CD integration

GitHub Actions workflow `.github/workflows/terraform.yml` (deferred deliverable):

- **On PR**: `terraform plan` runs, output posted as PR comment; reviewers see proposed changes before approving
- **On merge to main**: `terraform apply` gated behind manual approval (environment protection rule)
- **Drift detection**: scheduled `terraform plan` weekly; alert if state drifts from declared config

At this stage: workflow file scaffolded; activation when the CI/CD platform formally lands.

### Provider version pinning

`versions.tf`:

```hcl
terraform {
    required_version = "~> 1.10"
    required_providers {
        cloudflare = {
            source  = "cloudflare/cloudflare"
            version = "~> 4.50"
        }
        b2 = {
            source  = "Backblaze/b2"
            version = "~> 0.10"
        }
        grafana = {
            source  = "grafana/grafana"
            version = "~> 3.18"
        }
        tailscale = {
            source  = "tailscale/tailscale"
            version = "~> 0.18"
        }
        github = {
            source  = "integrations/github"
            version = "~> 6.4"
        }
    }
}
```

Renovate Bot (per `docs/stack.md`) updates provider versions via PR; reviewer + plan-output validates before merge.

### What this enables operationally

- **DNS change**: edit `cloudflare/dns.tf`, `terraform plan` → review → `apply` → DNS updated. Audit trail in git history.
- **Add WAF rule**: edit `cloudflare/waf.tf`, plan, apply. No clicks in Cloudflare dashboard.
- **Rotate Tailscale ACL**: edit `tailscale/acls.tf`, plan, apply. Per-user network access changes are reviewable PRs.
- **Spin up new B2 log bucket**: add to `backblaze/buckets.tf`, plan, apply.
- **Onboard new tenant domain to Cloudflare**: add `module "tenant_xyz"` calling `modules/cloudflare-zone`, plan, apply. Reusable, consistent.

### Disaster recovery

- **State file lost**: `terraform import` resources from existing config; documented procedure in `ops/terraform/README.md`
- **Provider account compromised**: rotate API tokens in Vault; re-render tfvars; `terraform plan` shows no drift if attacker did nothing; immediate apply if drift
- **Drift between state and reality**: weekly scheduled `terraform plan` alerts; reconciliation procedure in runbook

### Cost

Provider tooling: $0 (Terraform CLI is free; Backblaze B2 state storage <$0.01/month; Grafana Cloud free tier; Cloudflare free tier; Tailscale free tier; GitHub Free plan).

## Consequences

**Easier:**

- **Third-party config in git** — every Cloudflare WAF rule, every B2 bucket policy, every Tailscale ACL is reviewable as code
- **Reproducible** — destroying and recreating Cloudflare zone or B2 bucket is `terraform apply` away
- **Audit trail** — git history shows every config change with author + timestamp + reason
- **PR review for infrastructure** — proposed third-party changes visible before applied
- **Drift detection** — discrepancy between state and reality is alertable, not silent
- **Onboarding** — new operator reads `ops/terraform/` to understand third-party setup; no need to log into 5 different dashboards

**Harder:**

- **Five Terraform providers to keep updated** — Renovate handles, but reviewer time real
- **State management discipline** — corrupt state = pain; mitigated by versioned B2 + Object Lock
- **Secrets handling complexity** — Vault Agent → tfvars → Terraform → provider — multi-step; each step a potential failure point
- **Provider quirks** — each provider has its own conventions; learning curve real
- **Hostinger VPSs stay outside Terraform** — by choice (provider maturity), not by absence of a provider; manual provisioning remains, documented in runbook, and the choice is revisited at `hostinger/hostinger` 1.x

## Alternatives considered

### Pulumi instead of Terraform

Decision rejected — Terraform has dominant ecosystem and community; Pulumi is interesting but smaller footprint at the reference deployment's scale. Migration path always available.

### Manual via dashboards (no IaC for third-party)

Decision rejected — manual configuration drifts silently, and a PR diff is the only reviewable record of what a WAF rule or an Object Lock policy actually became. A dashboard shows the current value; it does not show who changed it, when, or against what reasoning.

### Crossplane

Decision rejected — Crossplane requires Kubernetes (we don't run k8s per [ADR-0081](0081-service-mesh-not-adopted.md) implication). Adopting Crossplane requires adopting k8s.

### Bicep / CloudFormation / per-cloud native IaC

Decision rejected — vendor-specific (Bicep = Azure, CloudFormation = AWS); we're multi-vendor (Cloudflare + B2 + Grafana Cloud + Tailscale + GitHub). Terraform is the multi-vendor lingua franca.

### Ansible for everything (no Terraform)

Decision rejected — Ansible is procedural; Terraform is declarative-with-state. For third-party services, declarative-with-state is the right model (drift detection, plan-before-apply, state as source of truth). Ansible remains right tool for host config (procedural, idempotent, ssh-driven). Use right tool per concern.

### Adopt the community `hostinger/hostinger` Terraform provider for VPS provisioning

Decision rejected — but on maturity grounds, not availability. The provider **does exist**: `hostinger/hostinger` has been in the Terraform Registry since April 2025. It is community-tier (no HashiCorp partner status) and still on the 0.1.x line, i.e. explicitly pre-stable — breaking changes between minor releases are expected, and there is no support commitment behind it.

Against that: the three hosts are provisioned **once** in the project's lifetime and then live under Ansible. Automating a one-time step buys almost nothing, while a pre-1.0 provider in `versions.tf` is a permanent dependency that must be tracked, upgraded, and debugged. The trade is unfavourable at this shape of deployment.

Reconsider when either condition holds: the provider reaches **1.x** (stable API surface, real deprecation policy), or hosts start being created and destroyed often enough that manual provisioning becomes a genuine operational cost rather than a one-off runbook step.

## See also

- [ADR-0034](0034-feature-flags-progressive-delivery.md) — feature flags also config-as-code
- [ADR-0037](0037-dependency-security-and-sbom.md) — Renovate Bot for dependency updates
- [ADR-0077](0077-secrets-management-vault.md) — Vault feeds Terraform's tfvars
- [ADR-0086](0086-capacity-planning-baseline.md) — VPS scope (manual provisioning)
- [ADR-0110](0110-log-storage-loki-clickhouse.md) — B2 buckets Terraform manages
- [ADR-0111](0111-zero-trust-security-posture.md) — Tailscale ACLs Terraform manages
- [ADR-0112](0112-host-hardening-firewall-docker.md) — Ansible scope (complementary, not overlapping)
- [ADR-0113](0113-multi-layer-ddos-protection.md) — Cloudflare WAF rules Terraform manages
- [ADR-0117](0117-operations-dashboard-stack.md) — sister ADR (operational tooling)
