# Terraform + provider version pins
# Per ADR-0118.
# Renovate Bot updates these via PR; reviewer + plan-output validates before merge.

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
