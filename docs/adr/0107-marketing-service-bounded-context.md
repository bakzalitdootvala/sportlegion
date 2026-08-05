# 0107. Marketing service bounded context — ninth service of the platform

- **Status:** Proposed
- **Date:** 2026-05-15
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-15 — Proposed (formalises the addition of `sportlegion_marketing` as the ninth platform service; complements the [ADR-0071](0071-service-decomposition-nine-services.md) amendment that updates the service-decomposition record).

## Context

The other eight services in [ADR-0071](0071-service-decomposition-nine-services.md) — booking, bot, ai, payments, notifications, search, warehouse, realtime — hold clean bounded contexts. Without a service of its own, marketing folds implicitly into:

- `sportlegion_notifications` (delivery of marketing messages, channel templates)
- `sportlegion_warehouse` (analytics on user behaviour)
- `sportlegion_ai` (recommendation engine that surfaces personalised content)

This implicit handling has obvious gaps:

- **Campaign orchestration** (one-off promotions, recurring lifecycle messages, A/B test variants, scheduled sends) has no clear owner. Notifications knows how to deliver; it does not know how to *decide* what campaigns to run.
- **Audience segmentation** (defining cohorts like "women 25-35 in Mumbai inactive >14 days with active subscription") sits at the intersection of warehouse marts and notifications send-lists, with neither natural owner.
- **A/B experimentation** (testing subject lines, send times, channel choice, message bodies) wants a dedicated framework with statistical-significance tracking.
- **Lifecycle automation** ("if user hasn't booked in 14 days, trigger re-engagement" rules) is a workflow engine concern that doesn't fit clean in any of the eight existing services.
- **Attribution** (acquisition source → first session → conversion → LTV) needs a dedicated tracking layer integrating warehouse data with marketing-channel signals.
- **Cross-channel orchestration** ("if push not opened in 24h → email; if email not opened in 48h → WhatsApp") is a cadence-rules engine, separate from any single-channel transport.

Conflating these into existing services bloats those services beyond their core responsibility and confuses bounded contexts. The cleanest answer is a **dedicated marketing service**.

Marketing is deliberately inside the platform's scope: campaign orchestration, segmentation, and attribution generate real load and real data dependencies — warehouse reads, notification fan-out, event volume, per-tenant consent state. Leaving them out of the architecture does not remove them from the system; it leaves them undesigned, to be improvised later against services that were never shaped for them.

## Decision

**`sportlegion_marketing` is added as the ninth service of the platform. It owns campaign orchestration, audience segmentation, A/B experimentation, lifecycle communication automation, and attribution. It delegates all message delivery to `sportlegion_notifications` and reads (only) from `sportlegion_warehouse` for segmentation and attribution data.**

[ADR-0071](0071-service-decomposition-nine-services.md) is amended to reflect the new service-decomposition state — nine services, not eight.

### Bounded responsibilities

#### In scope

- **Campaign management** — CRUD on campaigns; types: one-off (single-time send), recurring (daily/weekly cadence), triggered (event-driven)
- **Audience segmentation** — define cohorts via parameterised SQL templates against ClickHouse marts; materialise segments into addressable lists; refresh segments on schedule or on-demand
- **A/B experiments** — create experiments, assign variants, compute statistical significance, conclude experiments, declare winners
- **Lifecycle automation** — declarative rules ("when X event happens to user matching Y segment, trigger Z campaign"); rule engine evaluates against domain event stream
- **Attribution** — record touchpoints (acquisition source, campaign opens, clicks, etc.); compute attribution paths (last-touch, first-touch, time-decay, linear); persist for analytical use
- **Template library** — versioned templates (cross-channel: email, push, WhatsApp, SMS); rendering coordination; variant management for experiments
- **Cross-channel cadence rules** — declarative chains ("send X via push; if no engagement in 24h, send via email; if no engagement in 48h, send via WhatsApp")
- **Frequency capping** — enforce per-user max marketing messages per period

#### Out of scope (delegated)

- **Actual delivery** — `sportlegion_notifications` handles all SMS/email/push/WhatsApp/voice transport
- **Source-of-truth user data** — `sportlegion_booking` owns user profile, membership state, booking history
- **Payment data** — `sportlegion_payments` owns subscription state, charge history
- **AI-generated content** — `sportlegion_ai` owns LLM-driven personalised content; marketing service consumes generated content via API
- **Real-time delivery** — `sportlegion_realtime` owns WebSocket push for in-app real-time UI; marketing focuses on scheduled outbound

### Architectural boundaries

```
┌─────────────────────┐
│ sportlegion_booking │ ──user.registered, booking.completed, etc.──▶ ┌─────────────────────────┐
└─────────────────────┘                                                │                         │
                                                                       │ sportlegion_marketing   │
┌─────────────────────┐                                                │                         │
│ sportlegion_payments│ ──subscription.cancelled, payment.failed──▶    │   - campaigns           │
└─────────────────────┘                                                │   - audiences           │
                                                                       │   - experiments         │
┌─────────────────────┐                                                │   - automation rules    │
│ sportlegion_warehouse│ ──warehouse.feature_view_updated──▶           │   - attribution         │
│  (read-only marts)  │ ◀──segmentation queries──                      │                         │
└─────────────────────┘                                                └─────────────┬───────────┘
                                                                                     │
                                                                                     │ campaign.dispatch.v1
                                                                                     ▼
                                                                       ┌─────────────────────────┐
                                                                       │ sportlegion_notifications│
                                                                       │ (actual delivery)       │
                                                                       └─────────────────────────┘
```

### Data ownership

`sportlegion_marketing_db` (Postgres):

- `campaigns` — campaign definitions, schedule, target audience, channel config
- `audiences` — segment definitions (parameterised query template); materialised counts cached
- `audience_members` (materialised; refreshed periodically) — user_ids in current cohort
- `experiments` — A/B experiment metadata, variants, sample size, significance thresholds
- `experiment_assignments` — sticky variant assignment per (user_id, experiment_id)
- `automation_rules` — lifecycle trigger definitions
- `attribution_touchpoints` — recorded events (clicks, opens, signups attributed to source)
- `attribution_paths` — computed attribution chains
- `templates` — versioned cross-channel template library

ClickHouse (read-only via `sportlegion_warehouse`): used for segmentation queries against marts (e.g. `mart_user_engagement_daily`).

### Event surface

Publishes (`sportlegion.marketing.events`):

- `campaign.scheduled.v1` — new campaign queued for execution
- `campaign.launched.v1` — campaign send batch initiated
- `campaign.completed.v1` — all sends finished; metrics snapshot stored
- `audience.materialised.v1` — segment refreshed; new member count available
- `experiment.variant_assigned.v1` — user assigned to variant (one-off when first encountered)
- `experiment.concluded.v1` — A/B experiment ended; winner declared (or null on no-significance)
- `automation.rule_triggered.v1` — lifecycle rule fired for a user
- `attribution.conversion_attributed.v1` — conversion event recorded with attribution chain

Consumes (broad subscription across upstream services):

- From `sportlegion.booking.events`: `user.registered.v1`, `booking.completed.v1`, `booking.no_show.v1`, `tenant.provisioned.v1`
- From `sportlegion.payment.events`: `subscription.activated.v1`, `subscription.cancelled.v1`, `payment.failed.v1`
- From `sportlegion.ai.events`: `ai.recommendation_generated.v1`
- From `sportlegion.warehouse.events`: `warehouse.feature_view_updated.v1` (refreshes audience materialisation)

### REST API

Versioned under `/api/v1/...`:

- `/campaigns/...` — CRUD, schedule, send, analytics
- `/audiences/...` — define, materialise, list members
- `/experiments/...` — setup, variant assignment, results
- `/automation/...` — lifecycle rule CRUD
- `/templates/...` — template library mgmt
- `/attribution/...` — conversion path queries

All endpoints require staff JWT or service JWT per [ADR-0080](0080-service-to-service-auth.md). End users have no direct interaction with this service; their experience is mediated by other services consuming marketing's outputs.

### Engineering practices specific to marketing

#### Statistical rigour for experiments

A/B experiments require sample-size and significance discipline:

- **Minimum sample size per variant**: configurable (default 1000)
- **Significance threshold**: p ≤ 0.05 default
- **Multiple-comparison correction**: Bonferroni when running > 3 simultaneous experiments on overlapping populations
- **Sequential testing** (peeking-corrected): support always-valid p-values via Wald test for early stopping

`scipy.stats` for the underlying calculations.

#### Frequency capping enforcement

Per-user marketing-message frequency cap enforced at dispatch decision:

- Default: max 3 marketing-class messages per user per week
- Per-tenant override
- Per-user override (preferences page)
- Cap counts marketing class only; transactional/utility/auth messages uncapped

#### Quiet hours enforcement

Per [ADR-0104](0104-timezone-handling-invariant.md) timezone awareness:

- Default quiet hours: 22:00 - 08:00 user local time
- Per-tenant configurable
- Per-user configurable
- Marketing-class messages deferred to next acceptable window
- Critical/transactional messages bypass quiet hours

#### Lifecycle rule engine

Declarative YAML rules:

```yaml
rule: re_engagement_14_day
trigger:
  event: user.no_booking_in_window
  window_days: 14
target_audience:
  segment: active_subscribers
  exclude:
    - currently_paused
    - tenant_excluded_from_marketing
campaign:
  template: re_engagement_14d
  channels:
    - push
    - whatsapp_utility  # if outside CSW, falls back per ADR-0096
    - email
  cadence: cascade_with_24h_intervals
limits:
  max_per_user_per_30_days: 1
```

Rules versioned, tested via dry-run before activation.

### Per-region UX awareness

Marketing campaigns aware of per-region UX patterns per [ADR-0021](0021-compliance-posture.md):

- IN tenants: Cult.fit-style language ("freeze", "credits", "referrals")
- US tenants: Mindbody-style language ("class pack", "membership freeze", "guest pass")
- EU tenants: Glofox-style language ("session credits", "membership pause")

This is data, not code — different template variants per region.

### Compliance posture

- **DPDP**: marketing campaigns to IN users respect quiet hours (per timezone), DND opt-out (per [ADR-0095](0095-trai-dlt-sms-msg91.md)), explicit consent (recorded in `sportlegion_booking_db.user_preferences.marketing_consent`)
- **GDPR**: marketing campaigns to EU users respect freely-given-consent record; opt-out always honoured immediately
- **CCPA**: marketing campaigns to US users respect "Do Not Sell My Personal Information" preference
- **18+ guarantee** per [ADR-0097](0097-universal-18-plus-age-gate.md): no minor-targeted marketing because no minors on platform
- **PII redaction** per [ADR-0100](0100-pii-redaction-presidio.md): if marketing service ever calls LLM (for content generation), Presidio applies

### Tier classification

Marketing service is **Tier 2** (degradation does not block transactional flows):

- Availability target: 99.9% (per [docs/quality-targets.md](../quality-targets.md))
- Latency: p95 < 500ms for campaign API; segment materialisation latency p95 < 5min for cohorts < 100k
- RTO: ≤ 2 minutes
- RPO: ≤ 5 minutes (in-flight campaign state may need replay; lost campaign metadata acceptable)

### Strategic docs

Beyond the service code, `docs/marketing/` holds strategic-level documents:

- Channel matrix per region
- GTM playbook per region (US, EU, IN)
- Brand guidelines
- Pricing strategy
- Lifecycle communication map
- SEO and content strategy

These are non-code artefacts but live in the repo to maintain the engineering-meets-product holistic view.

## Consequences

**Easier:**

- **Clean bounded contexts** — no service is bloated with marketing concerns; each service owns one domain
- **Marketing capability becomes first-class** — campaigns, A/B tests, lifecycle rules are real product features, not afterthoughts
- **Multi-region UX patterns supported** — Cult.fit, Mindbody, Glofox UX language all expressible as template variants
- **Audit and compliance tractable** — single service owns marketing-consent, marketing-frequency, marketing-attribution; auditor's questions have a single answer location

**Harder:**

- **Ninth service to operate** — additional Docker image, deploy cadence, monitoring dashboard, on-call awareness
- **Cross-service event coordination** complexity grows — marketing subscribes to broad event streams; consumer-group management spans more topics
- **Statistical-rigour discipline required** — A/B experiments easy to do badly; the framework enforces minimums but reviewers must understand
- **Strategic doc maintenance** — `docs/marketing/` content needs ongoing care to remain useful (vs becoming stale slogans)

## Alternatives considered

### Keep marketing folded into notifications

Decision rejected — see Context. Bounded-context confusion + bloated notifications service.

### Marketing as part of warehouse (analytical perspective)

Decision rejected — warehouse is read-only analytical; marketing has write-side concerns (campaign state, experiment state) that don't fit warehouse posture.

### Outsource to a third-party marketing automation vendor (CleverTap, MoEngage, Braze)

Decision rejected — each of these platforms wants to own the customer profile and the event stream, which duplicates the warehouse ([ADR-0083](0083-warehouse-star-schema-scd2.md)) and the event taxonomy ([ADR-0078](0078-inter-service-event-taxonomy.md)) and splits attribution across two sources of truth. The segmentation data already lives in the warehouse, so what the vendor adds is mostly a UI, in exchange for a per-tenant PII export. In a real production deployment integrating one of them could be a valid choice. Reversible by future ADR.

### Keep marketing as docs-only (strategic, no code)

Decision rejected — campaigns, experiments, and attribution are write-side state with their own lifecycle. Describing them without modelling them leaves the event contracts and warehouse reads they depend on undefined. Code + docs is the chosen scope.

## See also

- [ADR-0021](0021-compliance-posture.md) — multi-region compliance framing (amended)
- [ADR-0034](0034-feature-flags-progressive-delivery.md) — feature flags including `marketing_lifecycle_automation_enabled`, `marketing_experiments_enabled`
- [ADR-0071](0071-service-decomposition-nine-services.md) — service decomposition (amended to nine services)
- [ADR-0072](0072-database-per-service.md) — `sportlegion_marketing_db` follows the per-service DB pattern
- [ADR-0073](0073-multi-tenancy-organization.md) — per-tenant marketing config
- [ADR-0078](0078-inter-service-event-taxonomy.md) — event taxonomy extended with marketing.* events
- [ADR-0079](0079-rabbitmq-topology.md) — marketing service consumer groups
- [ADR-0080](0080-service-to-service-auth.md) — S2S JWT for marketing → notifications dispatch
- [ADR-0095](0095-trai-dlt-sms-msg91.md) — promotional SMS via DLT promotional category
- [ADR-0096](0096-push-notification-fallback.md) — cross-channel cascade rules
- [ADR-0097](0097-universal-18-plus-age-gate.md) — adults-only stance for marketing tone
- [ADR-0100](0100-pii-redaction-presidio.md) — PII protection if marketing calls LLM
- [ADR-0104](0104-timezone-handling-invariant.md) — quiet hours per user local time
- [ADR-0106](0106-membership-freeze-pause.md) — pause-state-aware lifecycle rules
- [docs/quality-targets.md](../quality-targets.md) — Tier 2 SLOs for marketing service
