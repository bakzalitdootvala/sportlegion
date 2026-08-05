# Tailscale ACLs — bastion access posture per ADR-0111 + ADR-0117.
# Operators and CI runners get scoped access; principle of least privilege.

provider "tailscale" {
  api_key = var.tailscale_api_key
  tailnet = var.tailscale_tailnet
}

resource "tailscale_acl" "main" {
  acl = jsonencode({
    # ============================================================
    # Tag Owners — who can apply these tags to nodes
    # ============================================================
    tagOwners = {
      "tag:operator"      = ["autogroup:admin"]
      "tag:host-eu"       = ["autogroup:admin"]
      "tag:host-us"       = ["autogroup:admin"]
      "tag:host-in"       = ["autogroup:admin"]
      "tag:ci-runner"     = ["autogroup:admin"]
      "tag:dashboard"     = ["autogroup:admin"]
    }

    # ============================================================
    # Groups
    # ============================================================
    groups = {
      "group:operators" = [
        # Add operator emails here
        # "operator@sportlegion.example"
      ]
      "group:reviewers" = [
        # Read-only access
      ]
    }

    # ============================================================
    # ACLs — explicit allow rules; default deny
    # ============================================================
    acls = [
      # Operators can SSH to all hosts on WireGuard interface (10.0.0.0/24)
      # and access dashboards (Cockpit :9090, Portainer :9443, Grafana :3000)
      {
        action = "accept"
        src    = ["group:operators"]
        dst    = [
          "tag:host-eu:22",
          "tag:host-us:22",
          "tag:host-in:22",
          "tag:host-eu:9090",  # Cockpit
          "tag:host-us:9090",
          "tag:host-in:9090",
          "tag:dashboard:9443",  # Portainer Server (Host A)
          "tag:dashboard:3000",  # Grafana
        ]
      },

      # Reviewers — read-only access to Grafana only
      {
        action = "accept"
        src    = ["group:reviewers"]
        dst    = ["tag:dashboard:3000"]
      },

      # Hosts can talk to each other on WireGuard subnet (cluster traffic)
      {
        action = "accept"
        src    = ["tag:host-eu", "tag:host-us", "tag:host-in"]
        dst    = ["tag:host-eu:*", "tag:host-us:*", "tag:host-in:*"]
      },

      # CI runners can reach hosts on SSH only (for deploy)
      {
        action = "accept"
        src    = ["tag:ci-runner"]
        dst    = [
          "tag:host-eu:22",
          "tag:host-us:22",
          "tag:host-in:22",
        ]
      },
    ]

    # ============================================================
    # SSH — Tailscale SSH for ephemeral CA-signed key access
    # ============================================================
    ssh = [
      {
        action = "check"            # require fresh check (every 12h)
        src    = ["group:operators"]
        dst    = ["tag:host-eu", "tag:host-us", "tag:host-in"]
        users  = ["operator"]
      }
    ]

    # ============================================================
    # Auto-approvers for subnet routes (10.0.0.0/24 from each host)
    # ============================================================
    autoApprovers = {
      routes = {
        "10.0.0.0/24" = ["tag:host-eu", "tag:host-us", "tag:host-in"]
      }
    }
  })
}
