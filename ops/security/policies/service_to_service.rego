# =============================================================================
# Service-to-service authorization
# Per ADR-0080 + ADR-0111
#
# Default deny. Each rule states an explicit allow.
# Caller identity is SPIFFE URI: spiffe://sportlegion.internal/service/{name}
# =============================================================================

package sportlegion.authz.service_to_service

default allow := false
default reason := "no matching policy — denied by default"

# -----------------------------------------------------------------------------
# Booking → Payments — booking confirms payment when user pays
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-booking"
    input.target_service == "sportlegion-payments"
    input.method == "POST"
    startswith(input.path, "/api/v1/charges")
}
reason := "booking → payments: charge creation" if allow

# -----------------------------------------------------------------------------
# Bot → Booking — bot looks up users + creates bookings on behalf of user
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-bot"
    input.target_service == "sportlegion-booking"
    input.method in {"GET", "POST"}
    startswith(input.path, "/api/v1/users")
}
reason := "bot → booking: user lookup / linking" if allow

allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-bot"
    input.target_service == "sportlegion-booking"
    input.method == "POST"
    startswith(input.path, "/api/v1/bookings")
}
reason := "bot → booking: create booking on behalf of user" if allow

# -----------------------------------------------------------------------------
# Bot → AI — bot delegates conversational reasoning to AI service
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-bot"
    input.target_service == "sportlegion-ai"
    input.method in {"GET", "POST"}
    startswith(input.path, "/api/v1/conversations")
}
reason := "bot → ai: conversation handoff" if allow

# -----------------------------------------------------------------------------
# AI → Booking — AI reads catalog + user history for recommendations
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-ai"
    input.target_service == "sportlegion-booking"
    input.method == "GET"
    valid_paths := {"/api/v1/users", "/api/v1/bookings", "/api/v1/sessions", "/api/v1/classes"}
    some valid_path in valid_paths
    startswith(input.path, valid_path)
}
reason := "ai → booking: read catalog and history" if allow

# -----------------------------------------------------------------------------
# Search → Booking — read-only validation during reconciliation
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-search"
    input.target_service == "sportlegion-booking"
    input.method == "GET"
}
reason := "search → booking: read-only validation" if allow

# -----------------------------------------------------------------------------
# Marketing → Notifications — campaign delivery delegation
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-marketing"
    input.target_service == "sportlegion-notifications"
    input.method == "POST"
    startswith(input.path, "/api/v1/dispatch")
}
reason := "marketing → notifications: campaign dispatch" if allow

# -----------------------------------------------------------------------------
# Marketing → Booking — read user/profile for segmentation
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-marketing"
    input.target_service == "sportlegion-booking"
    input.method == "GET"
    startswith(input.path, "/api/v1/users")
}
reason := "marketing → booking: profile lookup for segmentation" if allow

# -----------------------------------------------------------------------------
# Marketing → Warehouse — read marts for audience materialization
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-marketing"
    input.target_service == "sportlegion-warehouse"
    input.method == "GET"
    startswith(input.path, "/api/v1/marts")
}
reason := "marketing → warehouse: read mart data for audience definitions" if allow

# -----------------------------------------------------------------------------
# Notifications → Bot — outbound messenger dispatch via bot transport
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-notifications"
    input.target_service == "sportlegion-bot"
    input.method == "POST"
    startswith(input.path, "/api/v1/dispatch")
}
reason := "notifications → bot: outbound messenger send" if allow

# -----------------------------------------------------------------------------
# Notifications → Booking — read user contact preferences
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-notifications"
    input.target_service == "sportlegion-booking"
    input.method == "GET"
    startswith(input.path, "/api/v1/users")
}
reason := "notifications → booking: contact preferences lookup" if allow

# -----------------------------------------------------------------------------
# Realtime → Booking — JWT verification fallback + tenant validation
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-realtime"
    input.target_service == "sportlegion-booking"
    input.method == "GET"
    startswith(input.path, "/api/v1/auth/verify")
}
reason := "realtime → booking: JWT verification" if allow

# -----------------------------------------------------------------------------
# Warehouse → All sources — periodic reconciliation reads
# (Warehouse uses dedicated Postgres roles per ADR-0115 for direct DB access;
#  HTTP path is only for occasional API-driven reconciliation queries)
# -----------------------------------------------------------------------------
allow if {
    input.caller == "spiffe://sportlegion.internal/service/sportlegion-warehouse"
    input.method == "GET"
    input.target_service in {
        "sportlegion-booking",
        "sportlegion-payments",
        "sportlegion-ai",
        "sportlegion-bot",
        "sportlegion-notifications",
        "sportlegion-marketing",
        "sportlegion-search"
    }
}
reason := "warehouse → source: reconciliation read" if allow
