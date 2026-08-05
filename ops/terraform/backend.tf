# Remote state in Backblaze B2 (S3-compatible API).
# Bucket has versioning + Object Lock (compliance mode, 30-day) — same posture
# as log archive per ADR-0110.
# Per ADR-0118.

terraform {
  backend "s3" {
    bucket = "sportlegion-tfstate"
    key    = "production/terraform.tfstate"
    region = "us-west-002"

    endpoints = {
      s3 = "https://s3.us-west-002.backblazeb2.com"
    }

    # B2 quirks — required for non-AWS S3-compatible backends
    skip_credentials_validation = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    use_path_style              = true
  }
}
