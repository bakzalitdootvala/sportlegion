# GitHub repo settings + branch protection as code.
# Per ADR-0118.

provider "github" {
  token = var.github_token
  owner = var.github_owner
}

resource "github_repository" "sportlegion" {
  name         = "sportlegion"
  description  = "Multi-tenant SaaS platform for sport-facility operators"
  homepage_url = "https://sportlegion.com"

  visibility   = "public"
  has_issues   = true
  has_projects = true
  has_wiki     = false

  allow_merge_commit     = false
  allow_squash_merge     = true
  allow_rebase_merge     = false
  allow_auto_merge       = false
  delete_branch_on_merge = true

  vulnerability_alerts = true

  topics = [
    "saas",
    "multi-tenant",
    "fastapi",
    "rag",
    "data-warehouse",
    "dbt",
    "airflow",
    "elasticsearch",
    "clickhouse",
    "postgres",
    "patroni",
    "wireguard",
    "zero-trust",
    "reference-architecture",
    "multi-region",
  ]

  squash_merge_commit_title   = "PR_TITLE"
  squash_merge_commit_message = "PR_BODY"
}

resource "github_branch_protection" "main" {
  repository_id = github_repository.sportlegion.node_id
  pattern       = "main"

  required_status_checks {
    strict   = true
    contexts = [
      "lint",
      "typecheck",
      "test-unit",
      "test-integration",
      "security-scan",
    ]
  }

  required_pull_request_reviews {
    dismiss_stale_reviews           = true
    require_code_owner_reviews      = true
    required_approving_review_count = 1
    require_last_push_approval      = true
  }

  enforce_admins         = false   # admin can emergency-merge
  allows_force_pushes    = false
  allows_deletions       = false
  required_linear_history = true
  require_signed_commits  = true   # all commits must be GPG/SSH-signed

  required_conversation_resolution = true
}

# Repo-level Actions secrets — values come from Vault, not stored in Terraform state
# (variables marked sensitive=true; reference only)
# Real secrets pushed via separate workflow that talks to Vault directly.
