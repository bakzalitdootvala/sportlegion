#!/usr/bin/env bash
# =============================================================================
# Refresh Cloudflare IP set in nftables
# Run via cron: 0 3 * * * /usr/local/bin/cloudflare-ips-update.sh
# Per ADR-0112, ADR-0113.
# =============================================================================

set -euo pipefail

CLOUDFLARE_IPV4_URL="https://www.cloudflare.com/ips-v4/"
TMPFILE="$(mktemp)"
trap "rm -f ${TMPFILE}" EXIT

# Fetch
if ! curl -fsSL --max-time 30 "${CLOUDFLARE_IPV4_URL}" > "${TMPFILE}"; then
    echo "ERROR: failed to fetch Cloudflare IPv4 list" >&2
    exit 1
fi

# Validate (must be at least 5 lines, all CIDR format)
if [ "$(wc -l < "${TMPFILE}")" -lt 5 ]; then
    echo "ERROR: Cloudflare IPv4 list suspiciously short" >&2
    exit 1
fi

if ! grep -qE '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/[0-9]+$' "${TMPFILE}"; then
    echo "ERROR: Cloudflare IPv4 list malformed" >&2
    exit 1
fi

# Atomically swap nftables set
ELEMENTS="$(tr '\n' ',' < "${TMPFILE}" | sed 's/,$//')"

nft -f - <<EOF
flush set inet sportlegion cloudflare_ipv4
add element inet sportlegion cloudflare_ipv4 { ${ELEMENTS} }
EOF

logger -t cloudflare-ips-update "Cloudflare IPv4 set refreshed: $(wc -l < "${TMPFILE}") entries"
