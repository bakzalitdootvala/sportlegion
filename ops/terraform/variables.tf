# Input variables.
# All sensitive values flagged sensitive=true to prevent accidental log emission.
# Values rendered to terraform.tfvars from Vault at plan-time (gitignored).
# Per ADR-0118.

# ============================================================
# Cloudflare
# ============================================================
variable "cloudflare_api_token" {
  description = "Cloudflare API token with zone:edit, account:read scopes"
  type        = string
  sensitive   = true
}

variable "cloudflare_account_id" {
  description = "Cloudflare account ID"
  type        = string
}

variable "cloudflare_zone_id_primary" {
  description = "Cloudflare zone ID for sportlegion.com (or current primary domain)"
  type        = string
}

# ============================================================
# Backblaze B2
# ============================================================
variable "b2_application_key_id" {
  description = "Backblaze B2 application key ID"
  type        = string
  sensitive   = true
}

variable "b2_application_key" {
  description = "Backblaze B2 application key (secret)"
  type        = string
  sensitive   = true
}

# ============================================================
# Grafana Cloud
# ============================================================
variable "grafana_cloud_api_key" {
  description = "Grafana Cloud API key with stack-admin scope"
  type        = string
  sensitive   = true
}

variable "grafana_cloud_org_slug" {
  description = "Grafana Cloud organisation slug"
  type        = string
}

# ============================================================
# Tailscale
# ============================================================
variable "tailscale_api_key" {
  description = "Tailscale API key for tailnet management"
  type        = string
  sensitive   = true
}

variable "tailscale_tailnet" {
  description = "Tailscale tailnet name (e.g. example@github)"
  type        = string
}

# ============================================================
# GitHub
# ============================================================
variable "github_token" {
  description = "GitHub personal access token (or GitHub App token) with repo + admin:org scope"
  type        = string
  sensitive   = true
}

variable "github_owner" {
  description = "GitHub org or user owning the repos"
  type        = string
  default     = "bakzalitdootvala"
}

# ============================================================
# Environment
# ============================================================
variable "environment" {
  description = "Deployment environment — production / staging / development"
  type        = string
  default     = "production"

  validation {
    condition     = contains(["production", "staging", "development"], var.environment)
    error_message = "environment must be one of: production, staging, development"
  }
}
