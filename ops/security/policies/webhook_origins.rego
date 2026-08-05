# =============================================================================
# Webhook origin validation
# Per ADR-0093 (payments), ADR-0094 (WhatsApp), ADR-0047 (Telegram)
#
# Webhooks must come from registered provider IPs + carry valid HMAC signature
# OPA checks IP origin; HMAC verification happens in service code (must access body)
# =============================================================================

package sportlegion.authz.webhook_origins

default allow := false

# -----------------------------------------------------------------------------
# Razorpay webhooks
# -----------------------------------------------------------------------------
razorpay_ips := {
    "52.66.219.226",     # Razorpay webhook source (illustrative — verify against current docs)
    "13.232.123.193"
}

allow if {
    input.path == "/webhooks/razorpay"
    input.source_ip in razorpay_ips
}

# -----------------------------------------------------------------------------
# Cashfree webhooks
# -----------------------------------------------------------------------------
cashfree_ips := {
    "52.140.16.186"      # illustrative — verify against current docs
}

allow if {
    input.path == "/webhooks/cashfree"
    input.source_ip in cashfree_ips
}

# -----------------------------------------------------------------------------
# Stripe webhooks
# -----------------------------------------------------------------------------
# Stripe publishes IP list at https://stripe.com/files/ips/ips_webhooks.json
# updated daily via cron + cached here for OPA
allow if {
    input.path == "/webhooks/stripe"
    input.source_ip in data.stripe_webhook_ips    # external data, refreshed daily
}

# -----------------------------------------------------------------------------
# Telegram webhooks
# -----------------------------------------------------------------------------
# Telegram sends from 149.154.160.0/20 and 91.108.4.0/22
telegram_ip_ranges := {
    "149.154.160.0/20",
    "91.108.4.0/22"
}

allow if {
    startswith(input.path, "/webhooks/telegram")
    net.cidr_contains_matches(telegram_ip_ranges, input.source_ip)
}

# -----------------------------------------------------------------------------
# WhatsApp Business API (via BSP — Gupshup/AiSensy) — IPs vary per BSP
# Provided as data injected by Vault from each BSP's published IP list
# -----------------------------------------------------------------------------
allow if {
    startswith(input.path, "/webhooks/whatsapp")
    input.source_ip in data.whatsapp_bsp_ips
}
