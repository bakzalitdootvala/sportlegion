# Terraform — third-party config-as-code

> Per [ADR-0118](../../docs/adr/0118-terraform-third-party-iac.md). Terraform manages **third-party services** (Cloudflare, Backblaze B2, Grafana Cloud, Tailscale, GitHub). VPS provisioning is manual (a `hostinger/hostinger` provider exists but is community-tier 0.1.x — deliberately not adopted, see ADR-0118). Host configuration is Ansible (see `ops/host/ansible/`).

## Quick start

```bash
# 1. Install Terraform 1.10+
brew install terraform   # macOS
# OR
asdf plugin add terraform && asdf install terraform 1.10.5

# 2. Render terraform.tfvars from Vault
vault agent -config=vault-agent.hcl
# (this reads secret/sportlegion/terraform/* and writes terraform.tfvars)

# 3. Initialise providers + remote state
terraform init

# 4. Plan changes
terraform plan -out=tfplan

# 5. Apply (after review)
terraform apply tfplan
```

## Directory layout

```text
ops/terraform/
├── versions.tf              # Terraform + provider version pins
├── backend.tf               # B2-backed remote state
├── variables.tf             # Input variable declarations (sensitive=true on tokens)
├── terraform.tfvars.example # Committed; placeholders only
├── terraform.tfvars         # Gitignored; rendered from Vault
├── cloudflare/              # DNS, WAF, Pages, Tunnels, Origin certs
├── backblaze/               # B2 buckets + Object Lock policies
├── grafana/                 # Grafana Cloud Loki + dashboards-as-code
├── tailscale/               # ACLs, device tags, OAuth clients
├── github/                  # Repo settings, branch protection
└── modules/
    └── cloudflare-zone/     # Reusable per-tenant-domain module
```

## State backend

State lives in **Backblaze B2** (S3-compatible). Bucket: `sportlegion-tfstate`. Versioning + Object Lock (compliance mode, 30-day retention) — same posture as log archive per [ADR-0110](../../docs/adr/0110-log-storage-loki-clickhouse.md).

## Secrets

API tokens are **never** committed. `terraform.tfvars` rendered from Vault at plan-time via `vault agent`. `terraform.tfvars` is gitignored.

Vault paths:

- `secret/sportlegion/terraform/cloudflare/api_token`
- `secret/sportlegion/terraform/b2/{key_id, key}`
- `secret/sportlegion/terraform/grafana_cloud/api_key`
- `secret/sportlegion/terraform/tailscale/api_key`
- `secret/sportlegion/terraform/github/token`

## CI/CD

GitHub Actions workflow (deferred):

- **PR**: `terraform plan` → output as PR comment
- **Merge to main**: `terraform apply` (gated, environment protection)
- **Weekly schedule**: drift detection via `terraform plan` → alert if non-empty

## What's NOT here

- **Hostinger VPS provisioning** — manual; documented in `docs/runbooks/host-provisioning.md` (deferred)
- **Host OS / Docker / firewall config** — Ansible at `ops/host/ansible/playbook.yml`
- **Application code deployment** — CI/CD (GitHub Actions, planned)
- **Database schema** — Alembic per service
- **Vault policies** — Vault HCL configs at `ops/vault/` (deferred)
- **OPA policies** — Rego at `ops/security/policies/`

See [ADR-0118](../../docs/adr/0118-terraform-third-party-iac.md) for full scope rationale.
