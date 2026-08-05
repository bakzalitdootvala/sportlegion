# Cloudflare DNS records for primary domain.
# Per ADR-0118.

provider "cloudflare" {
  api_token = var.cloudflare_api_token
}

# Apex A records — orange-cloud (proxied through Cloudflare)
resource "cloudflare_record" "apex_a_eu" {
  zone_id = var.cloudflare_zone_id_primary
  name    = "@"
  type    = "A"
  value   = "REPLACE_WITH_HOST_EU_PUBLIC_IP"
  ttl     = 1
  proxied = true
  comment = "Host EU; managed by Terraform"
}

resource "cloudflare_record" "apex_a_us" {
  zone_id = var.cloudflare_zone_id_primary
  name    = "@"
  type    = "A"
  value   = "REPLACE_WITH_HOST_US_PUBLIC_IP"
  ttl     = 1
  proxied = true
  comment = "Host US; managed by Terraform"
}

resource "cloudflare_record" "apex_a_in" {
  zone_id = var.cloudflare_zone_id_primary
  name    = "@"
  type    = "A"
  value   = "REPLACE_WITH_HOST_IN_PUBLIC_IP"
  ttl     = 1
  proxied = true
  comment = "Host IN; managed by Terraform"
}

# api.* CNAME pointing at apex (geo-steered by Cloudflare proxy)
resource "cloudflare_record" "api_cname" {
  zone_id = var.cloudflare_zone_id_primary
  name    = "api"
  type    = "CNAME"
  value   = "@"
  ttl     = 1
  proxied = true
  comment = "API endpoint; routed via Cloudflare geo-steering"
}

# Webhook subdomains
resource "cloudflare_record" "webhooks_cname" {
  zone_id = var.cloudflare_zone_id_primary
  name    = "webhooks"
  type    = "CNAME"
  value   = "@"
  ttl     = 1
  proxied = true
  comment = "Webhook ingress (Razorpay/Cashfree/Stripe/Telegram/WhatsApp)"
}

# CAA record — restrict cert issuance to Let's Encrypt
resource "cloudflare_record" "caa_letsencrypt" {
  zone_id = var.cloudflare_zone_id_primary
  name    = "@"
  type    = "CAA"
  data {
    flags = 0
    tag   = "issue"
    value = "letsencrypt.org"
  }
  ttl     = 3600
  comment = "CAA — only Let's Encrypt may issue certs for this domain"
}

# DMARC + SPF for email (when SendGrid configured)
resource "cloudflare_record" "spf_txt" {
  zone_id = var.cloudflare_zone_id_primary
  name    = "@"
  type    = "TXT"
  value   = "v=spf1 include:sendgrid.net -all"
  ttl     = 3600
  comment = "SPF — authorise SendGrid for transactional email"
}

resource "cloudflare_record" "dmarc_txt" {
  zone_id = var.cloudflare_zone_id_primary
  name    = "_dmarc"
  type    = "TXT"
  value   = "v=DMARC1; p=quarantine; rua=mailto:dmarc@sportlegion.com; ruf=mailto:dmarc@sportlegion.com; aspf=s; adkim=s"
  ttl     = 3600
  comment = "DMARC — quarantine spoofed mail, aggregate reports"
}
