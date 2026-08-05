# Backblaze B2 buckets per ADR-0110 (off-host log archive) + ADR-0118 (Terraform state).
# Object Lock in compliance mode — even root cannot delete files within retention.

provider "b2" {
  application_key_id = var.b2_application_key_id
  application_key    = var.b2_application_key
}

# ============================================================
# Terraform state bucket — versioned + Object Lock
# ============================================================
resource "b2_bucket" "tfstate" {
  bucket_name = "sportlegion-tfstate"
  bucket_type = "allPrivate"

  file_lock_configuration {
    is_file_lock_enabled = true
    default_retention {
      mode   = "compliance"
      period {
        duration = 30
        unit     = "days"
      }
    }
  }

  lifecycle_rules {
    file_name_prefix              = ""
    days_from_uploading_to_hiding = 90
    days_from_hiding_to_deleting  = 365
  }
}

# ============================================================
# Operational logs archive — 30-day Object Lock
# Per ADR-0110.
# ============================================================
resource "b2_bucket" "logs_archive" {
  bucket_name = "sportlegion-logs-archive"
  bucket_type = "allPrivate"

  file_lock_configuration {
    is_file_lock_enabled = true
    default_retention {
      mode   = "compliance"
      period {
        duration = 30
        unit     = "days"
      }
    }
  }

  lifecycle_rules {
    file_name_prefix              = ""
    days_from_uploading_to_hiding = 30
    days_from_hiding_to_deleting  = 90
  }
}

# ============================================================
# Security audit events — 7-year Object Lock
# Per ADR-0110 — self-imposed 7-year security-evidence policy, not a regulatory floor.
# ============================================================
resource "b2_bucket" "security_events" {
  bucket_name = "sportlegion-security-events"
  bucket_type = "allPrivate"

  file_lock_configuration {
    is_file_lock_enabled = true
    default_retention {
      mode   = "compliance"
      period {
        duration = 7
        unit     = "years"
      }
    }
  }

  # No lifecycle deletion — security events kept for 7 years minimum
}

# ============================================================
# Application keys for vector.dev shippers (per ADR-0110)
# ============================================================
resource "b2_application_key" "vector_logs_archive_writer" {
  key_name        = "vector-logs-archive-writer"
  bucket_id       = b2_bucket.logs_archive.bucket_id
  capabilities    = ["listFiles", "readFiles", "shareFiles", "writeFiles"]
}

resource "b2_application_key" "vector_security_events_writer" {
  key_name        = "vector-security-events-writer"
  bucket_id       = b2_bucket.security_events.bucket_id
  capabilities    = ["listFiles", "readFiles", "shareFiles", "writeFiles"]
}

# Outputs — push to Vault via vault-agent or manual
output "vector_logs_archive_key_id" {
  value     = b2_application_key.vector_logs_archive_writer.application_key_id
  sensitive = true
}

output "vector_logs_archive_key" {
  value     = b2_application_key.vector_logs_archive_writer.application_key
  sensitive = true
}

output "vector_security_events_key_id" {
  value     = b2_application_key.vector_security_events_writer.application_key_id
  sensitive = true
}

output "vector_security_events_key" {
  value     = b2_application_key.vector_security_events_writer.application_key
  sensitive = true
}
