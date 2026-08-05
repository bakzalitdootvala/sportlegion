# Grafana Cloud — Loki org config for off-host log archive per ADR-0110.
# Per ADR-0118.

provider "grafana" {
  cloud_access_policy_token = var.grafana_cloud_api_key
}

# Lookup our Grafana Cloud stack
data "grafana_cloud_stack" "main" {
  slug = var.grafana_cloud_org_slug
}

# Logs ingestion access policy (vector.dev shippers use this)
resource "grafana_cloud_access_policy" "vector_logs_writer" {
  region       = "eu"
  name         = "vector-logs-writer"
  display_name = "vector.dev log shippers (read-only on logs)"
  scopes       = ["logs:write", "metrics:write"]

  realm {
    type       = "stack"
    identifier = data.grafana_cloud_stack.main.id
  }
}

resource "grafana_cloud_access_policy_token" "vector_logs_writer_token" {
  region           = "eu"
  access_policy_id = grafana_cloud_access_policy.vector_logs_writer.policy_id
  name             = "vector-logs-writer-token"
  display_name     = "vector.dev shipper token"
  expires_at       = "2027-12-31T23:59:59Z"  # ~1 year; rotate annually per ADR-0038
}

# Output token for vector.dev config (push to Vault separately)
output "vector_logs_writer_token" {
  value     = grafana_cloud_access_policy_token.vector_logs_writer_token.token
  sensitive = true
}

# Logs read access — for Grafana dashboards
resource "grafana_cloud_access_policy" "dashboards_logs_reader" {
  region       = "eu"
  name         = "dashboards-logs-reader"
  display_name = "Self-hosted Grafana querying Cloud Loki for archived logs"
  scopes       = ["logs:read", "metrics:read"]

  realm {
    type       = "stack"
    identifier = data.grafana_cloud_stack.main.id
  }
}
