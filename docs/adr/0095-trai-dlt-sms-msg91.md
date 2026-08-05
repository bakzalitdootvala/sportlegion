# 0095. TRAI DLT compliance for SMS in India — MSG91 as IN-native provider

- **Status:** Proposed
- **Date:** 2026-05-03
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-03 — Proposed (design pass for India region; resolves SMS provider choice in light of TRAI's mandatory DLT registration framework).

## Context

Sending SMS to Indian mobile numbers (`+91` prefix) is **not** the same operational profile as sending SMS elsewhere. Since 2018, the Telecom Regulatory Authority of India (TRAI) has enforced an anti-spam framework called **DLT** (Distributed Ledger Technology) — a registry-of-truth implemented as a blockchain operated jointly by major telecom operators (Jio, Airtel, Vi, BSNL).

Sending one SMS to one Indian number requires three prior registrations:

1. **Entity registration** — the legal entity (PAN, GST, incorporation papers) registers on a DLT portal. KYC is real; turnaround is 2–7 business days. Once approved, the entity gets an Entity ID (PEID).
2. **Sender ID (Header) registration** — the 6-character alphanumeric identifier that displays as the sender (e.g. `SPRTLG`). Categorised by use (transactional / promotional / OTP). 1–3 business days.
3. **Template registration** — every distinct SMS message body must be pre-registered with placeholder syntax (`{#var#}`). Each template gets a unique Template ID. Approval 1–3 business days; rejected if wording deviates after the fact.

The API call to send an SMS must include both the **Template ID** and the **Entity ID (PEID)**; without them, the SMS is dropped at the carrier level. There is no "send anyway" path.

The provider question:

- **Twilio** technically works in India, but the operator is responsible for completing DLT registration themselves and passing IDs through Twilio API. This is doable but operationally burdensome for a multi-tenant SaaS where tenants would inherit the burden.
- **Indian-native providers** — MSG91, Gupshup, Kaleyra (Tata Communications), Karix, Exotel — all integrate with DLT registration as part of onboarding. They handle entity-on-portal proxying, sender-ID registration assistance, template approval workflows, and the Template-ID/Entity-ID header injection on every send. In practice, this turns DLT from an operations project into a managed-onboarding flow.

The platform's existing notification stack (per [ADR-0078](0078-inter-service-event-taxonomy.md), [ADR-0079](0079-rabbitmq-topology.md)) currently stages Twilio as a global SMS provider. For India-region sends, this becomes a friction point.

## Decision

**SMS for Indian destinations routes through MSG91, an India-native CPaaS provider with first-class DLT compliance. Twilio is dropped from the Indian SMS path.** Twilio remains the SMS provider for non-Indian destinations.

The routing decision is made at `sportlegion_notifications` send-time based on the destination MSISDN's country prefix. `+91` numbers route to MSG91; everything else routes to Twilio (or other regional provider as added later).

### Why MSG91 over alternatives

- **Strongest DX** of the Indian-native providers (clean REST API, good documentation, sane SDKs, observable failure semantics)
- **DLT registration helpers** — MSG91's web portal walks tenant operators through entity + header + template registration, abstracting much of the underlying complexity
- **Pricing** — competitive: ~₹0.15–0.18 per transactional SMS; ~₹0.10 OTP route
- **OTP-specialised route** — MSG91 has a dedicated OTP endpoint with sub-second delivery commitments; useful for time-sensitive auth flows
- **Multi-region** — MSG91 covers IN heavily but also supports international, useful for IN tenants with foreign customers

### Architectural integration

In `sportlegion_notifications`:

```
SmsTransport (abstract)
├── TwilioTransport          # global default
└── Msg91Transport           # IN-routed (via destination MSISDN prefix)
```

Routing logic at dispatch:

```
if msisdn.startswith("+91"):
    transport = msg91_transport
else:
    transport = twilio_transport
```

Decoupled behind the same shape of provider abstraction as [ADR-0015](0015-payment-provider-abstraction.md): the transport is selected at dispatch time from tenant config, so adding a second India SMS provider is a configuration change rather than a code change. Provider preference is configurable per tenant (Indian tenants can opt into different India SMS providers if MSG91 has issues).

### DLT registration as tenant-lifecycle concern

Tenant onboarding for Indian operators has explicit DLT-registration steps:

1. **During tenant provisioning**, `sportlegion_booking` admin flow surfaces an "India SMS setup" step
2. Step generates an MSG91-mediated registration link
3. Tenant operator completes:
   - Entity registration (proxied through MSG91)
   - Sender ID (Header) preference (e.g. `<TENANT-PREFIX>` like `YOGAGM`)
   - Template-set selection from a platform-curated catalogue (booking confirmation, reminder, payment receipt, OTP, etc.)
4. Returned IDs (PEID, Header, per-template IDs) stored in `sportlegion_notifications_db.tenant_dlt_registry`
5. Tenant moves from `pending_dlt_registration` to `sms_enabled` state

Tenants without completed DLT registration cannot send SMS — the platform enforces this before any send attempt and surfaces a clear admin-side error.

### Template management

DLT-registered templates are first-class versioned artefacts (similar pattern to WhatsApp templates per [ADR-0094](0094-whatsapp-business-api-bsp.md) and prompts per [ADR-0048](0048-prompt-versioning-and-lifecycle.md)):

- Template versions tracked in `template_registry`
- Status: draft → submitted → approved → live → deprecated
- Each language registered separately (Hindi + English at minimum for IN tenants)
- Variable placeholders use DLT's `{#var#}` syntax
- Send path resolves `(template_name, language, tenant)` → live template ID at dispatch time

### Pricing implications

SMS to India is not free. Current pricing (Q2 2026):

- Transactional MSG91: ~₹0.15/SMS = ~$0.0018/SMS at INR/USD ~83
- OTP MSG91: ~₹0.10/SMS = ~$0.0012/SMS

For comparison, WhatsApp utility templates inside CSW are **free**; outside CSW ~$0.003. SMS is competitive with paid WhatsApp and far cheaper than marketing WhatsApp (~$0.011). Routing logic per [ADR-0096](0096-push-notification-fallback.md) prefers WhatsApp inside CSW, falls to SMS outside CSW for time-sensitive messages.

### OTP and authentication

For 2FA / login OTP / payment OTP flows, the MSG91 OTP endpoint is preferred over the standard SMS endpoint:

- Sub-second delivery commitment (vs standard ~5s p95)
- Dedicated OTP-only sender header (less likely to be filtered as promotional)
- Built-in OTP generation and verification helpers (we still generate our own; their helpers are observed but not adopted)

OTP fallback chain (when both WhatsApp and primary SMS fail) is voice/IVR via Exotel per [ADR-0105](0105-voice-ivr-exotel-fallback.md).

### Carrier-level filtering and Sender ID quality

DLT-registered messages are still subject to carrier-level filtering (different from DLT enforcement, which is hard rejection). Quality signals affect deliverability:

- Sender ID **trust score** managed per-carrier; degraded by user spam reports
- Template **rejection rate** affects entity reputation across all senders under that PEID

The platform tracks delivery reports per carrier per template per tenant; when a template's delivery rate falls below 90% on any carrier, alert is raised and template review is triggered.

### What's explicitly out of scope

- **Promotional SMS marketing campaigns** — covered by `sportlegion_marketing` per [ADR-0107](0107-marketing-service-bounded-context.md), which uses different DLT-template registry (promotional category) and respects DND (Do-Not-Disturb) registration
- **Bulk SMS / shortcode flows** — not in scope; we use long-code/header sender IDs only
- **In-app two-way SMS conversations** — out of scope; conversational use cases go to WhatsApp/Telegram

## Consequences

**Easier:**

- **DLT compliance handled at provider layer.** Tenant operators see a wizard, not a regulatory framework. Onboarding becomes possible at scale.
- **Reduced operational burden** — no need for the platform team to maintain its own DLT entity registration; that's MSG91's responsibility.
- **Better Indian SMS deliverability** than Twilio, due to direct carrier relationships.
- **OTP latency improved** for Indian users via MSG91's dedicated OTP route.

**Harder:**

- **Two SMS provider integrations**. The dispatch logic carries provider routing complexity; testing covers both code paths.
- **Tenant onboarding friction** — Indian tenants face a real DLT registration step before they can send SMS. This is unavoidable; it is a regulatory requirement, not our choice. We make it as smooth as possible.
- **Template-rejection-induced campaign delays** — DLT template review is human-touched and unpredictable. Built-in slack in the lifecycle (live templates exist before they're needed for new launches).
- **Cross-tenant trust impact** — if one tenant's templates get repeatedly rejected, the entity-level reputation across MSG91 can degrade. Mitigation: per-tenant entity registration where MSG91 supports it (their multi-entity SaaS plans).

## Alternatives considered

### Twilio for India (status quo for non-India)

Decision rejected — Twilio's India support requires the customer to do DLT registration themselves; for a multi-tenant platform this would mean the platform either does it on tenants' behalf (huge ops burden) or pushes it onto each tenant (terrible onboarding UX). MSG91's wizard handles this natively.

### Gupshup for SMS (also our WhatsApp BSP per [ADR-0094](0094-whatsapp-business-api-bsp.md))

Decision rejected — Gupshup does support SMS, but their SMS DX is weaker than MSG91's (less-clean API for the platform-team integration; tenant-onboarding wizard less polished). Keeping the WhatsApp + SMS providers separate also avoids single-vendor concentration risk for IN messaging.

### Kaleyra (Tata Communications)

Decision rejected — pricing comparable; DX a notch behind MSG91; deeper enterprise focus that misaligns with a multi-tenant deployment at this tier.

### Karix

Decision rejected — old-school CPaaS; sales-cycle-heavy onboarding; weak self-serve; doesn't fit modern multi-tenant SaaS pattern.

### Exotel

Exotel is excellent for **voice/IVR** (and is the chosen voice provider per [ADR-0105](0105-voice-ivr-exotel-fallback.md)), but its SMS surface is secondary to its voice business. Decision: keep Exotel scoped to voice; use MSG91 for SMS.

### Bypass DLT (impossible)

Mentioned only to document: there is no path to send SMS to Indian numbers without DLT registration. Carriers drop unregistered traffic. Any "send anyway" would simply not deliver.

## See also

- [ADR-0015](0015-payment-provider-abstraction.md) — provider abstraction pattern (same shape used for SMS providers)
- [ADR-0034](0034-feature-flags-progressive-delivery.md) — feature flags including `sms_msg91_in_primary`, `sms_twilio_global`
- [ADR-0048](0048-prompt-versioning-and-lifecycle.md) — versioning lifecycle pattern (mirrored for DLT templates)
- [ADR-0077](0077-secrets-management-vault.md) — Vault paths for MSG91 credentials (per-tenant)
- [ADR-0094](0094-whatsapp-business-api-bsp.md) — WhatsApp via BSP (sister channel)
- [ADR-0096](0096-push-notification-fallback.md) — channel routing rules (WhatsApp inside CSW; SMS outside; voice fallback)
- [ADR-0105](0105-voice-ivr-exotel-fallback.md) — voice/IVR for OTP fallback when SMS fails
- [ADR-0107](0107-marketing-service-bounded-context.md) — promotional SMS via marketing service
