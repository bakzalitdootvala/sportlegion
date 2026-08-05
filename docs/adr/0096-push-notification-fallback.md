# 0096. Push notification fallback strategy — FCM primary, critical-path fallback to WhatsApp/SMS

- **Status:** Proposed
- **Date:** 2026-05-04
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-04 — Proposed (design pass for India region; addresses the well-documented Indian Android push-delivery problem and broader cross-channel reliability story).

## Context

Mobile push notifications appear to be a "solved" channel — Firebase Cloud Messaging (FCM) for Android and Apple Push Notification service (APNs) for iOS are the universally-deployed standard. In most markets they deliver reliably; in production EU and US deployments, FCM achieves ≥97% reachable-device delivery rates.

In India, this story breaks. The reasons are well-documented in mobile-engineering circles:

- **Android dominates India** at ~95% of mobile market share
- Of that ~95%, **Chinese OEMs (Xiaomi/MIUI/HyperOS, OPPO/ColorOS, Vivo/FuntouchOS, Realme)** comprise ~70%
- These OEM Android skins ship aggressive **battery-saver and background-app-killer** policies. Apps not in the foreground are silently restricted. FCM messages targeted to background apps are deprioritised or dropped, depending on the OEM's policy
- Even with `priority: high` and `apns-priority: 10` (where applicable), Indian Android FCM delivery rates measure as low as **40-60%** in worst-case OEM/app combinations
- The fix at the OEM level is a per-OEM SDK (Mi Push, OPPO Push, Vivo Push, Huawei HMS Push) that bypasses FCM and uses the OEM's native push channel

The platform's choice of how to handle this is a real architectural decision. Three serious options:

1. **FCM only** — accept the loss; tolerate ~50% delivery rates for critical paths in India. Operationally cheapest, customer-experience worst.
2. **Multi-OEM push aggregator** (CleverTap, MoEngage, OneSignal, WonderPush) — single SDK that abstracts FCM + Mi Push + OPPO Push + Vivo Push + Huawei HMS Push. Higher delivery rates; one more vendor in the stack.
3. **FCM + critical-path fallback** — FCM as primary; for messages where delivery is critical (booking confirmation, payment failure, OTP), the platform monitors for client-side acknowledgement and falls back to SMS or WhatsApp utility template if no ack arrives within a timeout window.

## Decision

**Push notifications use FCM (Android) and APNs (iOS) as primary. For critical-path messages, the platform adds a fallback layer: if delivery acknowledgement is not received within a per-message-class timeout window, the platform retries via WhatsApp utility template (preferred when CSW is open or template is auth-class) or SMS (always available). The OEM-multiplex aggregator path is not adopted.**

This is option 3: **FCM + critical-path fallback**.

### Why not the multi-OEM aggregator approach

Considered seriously and declined for the following reasons:

- **Vendor concentration**: CleverTap/MoEngage/OneSignal are large products that demand significant integration commitment; getting them wrong locks the platform into their broader feature set (analytics, segmentation, A/B testing, lifecycle automation) which conflicts with our ownership of those concerns in `sportlegion_marketing` per [ADR-0107](0107-marketing-service-bounded-context.md).
- **Multiplied SDK weight** on the mobile client side. Each OEM SDK adds APK size, permissions footprint, and battery cost — ironic in a system trying to deliver around battery-saver policies.
- **Diminishing returns vs cost**: the multiplex approach raises India delivery rates from ~50% to ~80%; the fallback approach raises critical-path delivery rates from ~50% to ~99% (because we *know* whether each critical message landed and we *act* if it didn't). For non-critical messages, ~50% is acceptable — those are reminder pings, not booking confirmations.
- **Aggregator recommendation in the future is reversible**: if delivery patterns change or a fitness reason emerges, adopting CleverTap is one ADR amendment away. Today it's overkill.

### Message classification

Push messages fall into three classes, which determine fallback behaviour:

| Class | Examples | Ack required | Fallback if no ack |
|---|---|---|---|
| **Critical** | booking confirmation, payment failure, OTP, class cancellation, no-show penalty | Yes, within 30s | WhatsApp utility template (preferred) → SMS |
| **Important** | reminder 1h before booking, capacity-full notification, recommendation suggestion | Best-effort, no fallback | None — accept ~50% IN delivery loss |
| **Marketing** | promotional offers, win-back, re-engagement | No | None — best-effort delivery, owned by `sportlegion_marketing` |

Class declared at send-time by the originating service. `sportlegion_notifications` enforces the corresponding fallback behaviour.

### Acknowledgement mechanism

The mobile client (when shipped — Phase 9+ in [ROADMAP](../ROADMAP.md)) sends an HTTP ack to `sportlegion_notifications` upon push receipt. The ack contains:
- `notification_id` (issued by notifications service, included in push payload)
- `received_at` timestamp
- `delivery_path` (`fcm` | `apns`)

Without a mobile client, the fallback decision falls back to a timer-based "we sent it; we assume failure if no behavioural signal" heuristic — far less precise. Pre-mobile-client phases of the roadmap rely on the timer heuristic for the critical-path classifier.

### Fallback chain timing

For critical-class messages:

1. `T=0`: FCM/APNs send → expected ack within ~5s p95
2. `T=30s`: no ack → fallback dispatch
3. **WhatsApp utility template** if (a) tenant has WhatsApp configured, (b) user MSISDN known, (c) appropriate template approved for the message class
4. **SMS via MSG91 (IN) or Twilio (non-IN)** if WhatsApp unavailable
5. `T=60s` from initial send: no ack and SMS not yet acknowledged → escalate to **voice IVR** for OTP class only (per [ADR-0105](0105-voice-ivr-exotel-fallback.md))
6. `T=300s`: give up; log escalated-failure event for observability

Times are configurable per message class via [ADR-0008](0008-timing-and-ttl-constants.md) timing constants.

### Cost of fallback

Per-message economics (approximate India rates):

- FCM/APNs: free
- WhatsApp utility (inside CSW): free
- WhatsApp utility (outside CSW): ~$0.003
- SMS (MSG91 IN): ~₹0.15 = ~$0.002
- Voice IVR (Exotel OTP route): ~₹2 = ~$0.024

Fallback is engaged on ~50% of Indian Android FCM attempts for critical-class only (estimated). Critical-class messages comprise ~10% of total notification volume. Cost impact: small absolute number, justified by reliability.

### Per-tenant configuration

Tenants can override default fallback behaviour via admin settings:

- Disable WhatsApp fallback (e.g. tenant didn't complete WhatsApp BSP onboarding)
- Disable SMS fallback (tenant doesn't want to pay for SMS for non-OTP cases)
- Adjust timing thresholds (rare; advanced operator only)
- Disable voice IVR escalation

Defaults are sensible for the typical Indian fitness operator profile.

### Quiet hours and frequency capping

Critical-class messages **bypass** quiet hours (booking is confirmed at 23:00; user gets the confirmation regardless). Important and marketing classes respect per-user quiet hours per [ADR-0107](0107-marketing-service-bounded-context.md).

Frequency capping (max N marketing pushes per user per week) applies only to marketing class. Critical and important classes are unbounded; they are by definition triggered by user action, not by the platform's outbound cadence.

### Failure observability

Per-channel delivery rates surfaced as Prometheus metrics:

- `notification_delivery_attempts_total{channel,tenant,class}`
- `notification_delivery_acks_total{channel,tenant,class}`
- `notification_fallback_engaged_total{from_channel,to_channel,tenant,class}`
- `notification_critical_path_failure_total{tenant,class}` — escalated to alerts

The DPDP Act and CERT-In incident-response posture per [ADR-0099](0099-multi-jurisdiction-breach-response.md) treats persistent critical-path delivery failure as an availability incident worth notifying users about (not as a privacy breach).

## Consequences

**Easier:**

- **Critical messages reliably delivered** — the messages where reliability matters most (booking confirmation, payment failure, OTP) reach 99%+ effective delivery via fallback, even on troublesome Indian Android.
- **No new aggregator vendor** — keeps the integration stack simpler and avoids feature-overlap with `sportlegion_marketing`.
- **Cross-channel cost paid only when needed** — fallback is engaged only on critical messages and only on missing ack; total fallback cost stays small.
- **Per-tenant flexibility** — operators can tune fallback behaviour to their own preferences and budgets.

**Harder:**

- **Important and marketing classes still suffer** the OEM Android delivery loss in India. This is accepted; for those classes, the cost of perfect delivery is not justified.
- **Mobile client must implement ack reliably** — without ack, the timer heuristic is imprecise and may engage fallback unnecessarily (extra SMS / WhatsApp cost) or miss real failures. Pre-mobile-client phases rely on the heuristic.
- **More code paths** — the dispatch logic in `sportlegion_notifications` carries the fallback chain decision tree; testing covers each branch.
- **WhatsApp template inventory required** — for each critical-class message type, an approved WhatsApp utility template must exist. This is operational cost on the template registry per [ADR-0094](0094-whatsapp-business-api-bsp.md).

## Alternatives considered

### FCM-only, accept the Indian Android loss

Decision rejected — losing ~50% of critical-class booking confirmations is not acceptable for a serious B2B2C SaaS positioning. The cost of fallback is trivial; the cost of the lost message is significant.

### Multi-OEM aggregator (CleverTap / MoEngage / OneSignal)

Decision rejected — feature-overlap with `sportlegion_marketing` (segmentation, A/B testing, lifecycle automation are aggregator selling points but are owned by us); APK weight; vendor concentration. Reversible decision; future ADR amendment can adopt if conditions warrant.

### Direct integration of OEM SDKs (Mi Push, OPPO Push, Vivo Push)

Decision rejected — significant per-OEM integration work, per-OEM credential management, and continuous maintenance against per-OEM API churn. Aggregators exist precisely to absorb this; if we want it, we adopt an aggregator. Doing it ourselves is non-trivial undifferentiated work.

### Polling-based "pull" notifications instead of push

Decision rejected — battery-cost on the mobile client side; user-experience latency increases significantly; not a serious option for a mobile-first product.

### WebPush / browser push only

Decision rejected — useful as a supplementary channel for browser users, but not a substitute for mobile push.

## See also

- [ADR-0006](0006-fail-open-for-auxiliary-systems.md) — fail-open principle for auxiliary systems (mirrored here for non-critical message classes)
- [ADR-0008](0008-timing-and-ttl-constants.md) — fallback timing constants
- [ADR-0034](0034-feature-flags-progressive-delivery.md) — feature flags including `push_fallback_critical_enabled`, `push_voice_escalation_enabled`
- [ADR-0078](0078-inter-service-event-taxonomy.md) — message-class field on dispatch events
- [ADR-0094](0094-whatsapp-business-api-bsp.md) — WhatsApp as fallback channel
- [ADR-0095](0095-trai-dlt-sms-msg91.md) — SMS as fallback channel (IN routing)
- [ADR-0099](0099-multi-jurisdiction-breach-response.md) — availability-incident treatment of persistent critical-path failures
- [ADR-0105](0105-voice-ivr-exotel-fallback.md) — voice IVR for OTP-class messages
- [ADR-0107](0107-marketing-service-bounded-context.md) — marketing class messages
