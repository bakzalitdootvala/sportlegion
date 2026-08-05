# 0034. Feature flags and progressive delivery strategy

- **Status:** Proposed
- **Date:** 2026-04-17
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-17 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one). 2026-04-26 — Amended: concrete project-specific feature-flag inventory added; integrations with ElasticSearch fallback ([ADR-0092](0092-search-engine-elasticsearch-primary.md)), HITL Tier-3 routing ([ADR-0069](0069-human-in-the-loop-interrupt-pattern.md)), Self-RAG critic loop ([ADR-0050](0050-self-rag-critic-loop.md)), multi-tenant migration toggles ([ADR-0073](0073-multi-tenancy-organization.md)).

## Context

Shipping a non-trivial change to production without a kill switch is taking an avoidable risk. A payment-provider change that breaks at peak hour, an AI-router rule that sends 100% of traffic to a model that then starts hallucinating, a schema-affecting migration whose application code assumes the expand-contract has completed — each has the same safe-deploy answer: put the new behaviour behind a flag, roll out gradually, and be able to turn it off within seconds when something goes wrong.

At current scope (31 architectural ADRs, 0 LOC), the question is not "do we add feature flags" — the answer is obviously yes for a system making safety-adjacent decisions and managing cross-region deploys. The question is: which flag system, what rollout patterns, and what is the policy that keeps the flag list from rotting into dead weight.

## Decision

### Self-hosted flag service (Unleash)

The flag backing store is **Unleash**, self-hosted alongside the other infrastructure on the primary host ([ADR-0031](0031-active-active-application-deployment.md)). Clients connect from each application process via the official SDKs (`UnleashClient` for Python).

Why self-hosted over managed (LaunchDarkly, Flagsmith Cloud, ConfigCat):

- Ties into the existing self-hosted stack ([ADR-0018](0018-opentelemetry-collector.md) observability story) — one deployment model, one backup story, one set of operational habits instead of two.
- No vendor lock-in on a cross-cutting concern; flag evaluations happen on every request path.
- Cost: zero recurring fee beyond one small-sized Unleash container.
- For a commercial deployment at scale, swap to a managed option behind the same SDK shape.

Why Unleash over Flagsmith self-hosted or a homemade flag service:

- Unleash is the mature OSS option. API-stable, well-documented rollout strategies, polyglot SDK support.
- A homemade flag service reinvents evaluation caching, rollout hashing, and auditing — none of which is the point of the project.

### Flag types

Flags are typed by lifecycle; the type is a field on the flag metadata and governs the cleanup policy (below).

- **Release flag.** Wraps a new feature during its rollout. Lifecycle: created → gated rollout → 100% → removed. Target lifetime: weeks.
- **Experiment flag.** A/B test or multi-arm selection. Lifecycle: created → enrolled users measured → winner wins, losers disabled → removed. Target lifetime: weeks to months.
- **Operational flag.** A kill switch for a behaviour that must be disableable on short notice. Not tied to a feature rollout; long-lived by design. Example: "disable new bookings while maintenance window is active."
- **Permission flag.** Access control for a capability tied to a user segment (tier, role, location). Long-lived, owned by product not by engineering.

### Rollout strategies

Unleash's rollout strategy is per-flag configuration; the following strategies are declared first-class:

- **Boolean.** On/off for everyone. For operational flags mostly.
- **Percentage rollout.** `enabled for random N%` with consistent hashing by `user_id` so the same user sees the same behaviour across requests.
- **Cohort rollout.** Enabled for a named list of users (beta testers, friendly gyms, internal accounts).
- **Regional rollout.** Per `Location.country_code` or per `User.home_region` ([ADR-0021](0021-compliance-posture.md)). Useful for multi-region deploys: launch in one country first, observe, expand.
- **Percentage with sticky cohort override.** The common case: 10% of users, plus all internal accounts always-on.

### Mandatory kill-switch surfaces

Some surfaces are non-negotiably behind an operational flag with a documented kill procedure:

- **Any payment-provider change.** New provider, new version of provider client, new fee policy — all behind a flag. Kill procedure in the [rolling-deploy-rollback runbook](../runbooks/README.md).
- **AI model-routing matrix changes** ([ADR-0024](0024-multi-provider-chat-model-router.md)). A routing rule that sends a new intent to a new provider ships behind a flag; the old routing is the control arm until the new one is measured.
- **Schema-affecting expand-contract migrations** ([ADR-0007](0007-migration-safety-policy.md)). The application-side read-preference toggle (old column vs new column) is a flag during the migration window.
- **Any non-idempotent tool added to the AI** ([ADR-0026](0026-tool-calling-scope-and-injection-defense.md)). If we ever relax the read-only rule — the new tool ships disabled by default, behind an explicit operational flag and feature-flag-scoped red-team tests.

### Evaluation mechanics

- **Consistent hashing** across all evaluations uses `user_id` (authenticated) or a pre-assigned `anonymous_id` cookie (pre-auth). Same user → same answer for the whole lifetime of the flag.
- **Local cache** of flag evaluations in each app process — **15-second TTL**, which is the Python SDK's actual default (`UnleashClient.refresh_interval = 15`), not the 30 seconds often assumed. Reduces Unleash server load and bounds evaluation latency to sub-millisecond.
- **Fail-static** on Unleash unavailability ([ADR-0006](0006-fail-open-for-auxiliary-systems.md) category) — and the precise behaviour matters, because the common assumption is wrong. When the flag server is unreachable the SDK **keeps serving the last state it successfully fetched**, rehydrated from its on-disk backup file at process start. A flag that was `true` stays `true` for the whole outage; it does **not** collapse to its default. Only a genuinely cold start with no backup file falls back to the per-call default. The SDK logs a `fallback_flag_evaluation` event that a Prometheus counter tracks.
- **Every kill switch carries a second, Unleash-independent tier.** This follows directly from fail-static: a kill switch that exists only in Unleash cannot turn anything *off* while Unleash is down — precisely the moment it is most likely to be needed. So each operational kill switch is also readable from an **environment variable or a Vault KV key**, and the evaluation order puts that tier **first**: if the env var / Vault key says "off", the feature is off regardless of what the flag server says or last said. This applies with particular force to the **LLM spend caps in [ADR-0113](0113-multi-layer-ddos-protection.md)** — a runaway-cost cut-off must fire without depending on the flag server being reachable, and a cost circuit-breaker wired solely to Unleash would be an expensive fiction.
- **Audit log** on every write to a flag (who toggled what, when, from where). Writes to Unleash itself produce an entry in our `audit_logs` table ([ADR-0011](0011-interaction-log-vs-audit-log.md)) via a webhook.

### Flag cleanup policy

This is what separates a working flag system from a drift swamp.

- Release flags carry a **target removal date** in their metadata, set at creation time — typically 4 to 8 weeks out.
- Release flags past their target date show up on a weekly dashboard. If the flag is still at 100% rollout, a PR to remove it is opened automatically (by `ops/scripts/flag-cleanup.py`).
- Experiment flags carry a **result-decision date** and are removed within 2 weeks of the decision.
- Operational flags have no removal date but are reviewed quarterly: still relevant? still understood? If no one remembers what it does, it gets removed along with the code.
- Dead flags (always-on or always-off, no reference from code) are detected by a CI grep-for-flag-key step; PRs that reference a dead flag fail CI.

### Project-specific feature-flag inventory

The flags below are documented as the **expected core set** at MVP — concrete use cases derived from existing ADR decisions. Each is registered in Unleash with its type, default, and rollout strategy at the relevant ROADMAP phase.

#### AI service flags (`sportlegion_ai`)

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `ai.self_rag_critic_loop_enabled` | Operational | `false` for 30 days post-Phase-8, then evaluated | Self-RAG critic-loop reranking | [ADR-0050](0050-self-rag-critic-loop.md) |
| `ai.tier3_hitl_interrupt_enabled` | Operational | `true` | Tier-3 sports route through HITL interrupt vs canned fallback | [ADR-0069](0069-human-in-the-loop-interrupt-pattern.md), [ADR-0061](0061-sport-catalog.md) |
| `ai.debate_graph_enrolment.<skill>` | Experiment | `false` per skill | Per-skill enrolment of multi-agent debate | [ADR-0054](0054-multi-agent-debate.md) |
| `ai.model_router.<intent>.provider` | Operational | per [ADR-0024](0024-multi-provider-chat-model-router.md) defaults | Switch provider for an intent (`gpt-5.6-sol` ↔ `claude-sonnet-5` ↔ `gemini-3.1-pro`) | [ADR-0024](0024-multi-provider-chat-model-router.md), [ADR-0049](0049-ai-model-version-pinning.md) |
| `ai.cohere_reranker_enabled` | Operational | `true`; `false` activates BGE fallback | Reranker primary vs fallback | [ADR-0043](0043-reranker-cohere-with-bge-fallback.md) |
| `ai.multimodal_voice_enabled` | Release | progressive 0% → 100% per Phase 16 | Voice-note transcription | [ADR-0060](0060-multimodal-ai-capabilities.md) |
| `ai.multimodal_vision_enabled` | Release | progressive 0% → 100% per Phase 16 | Vision-input form-check | [ADR-0060](0060-multimodal-ai-capabilities.md) |

#### Search service flags (`sportlegion_search`)

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `search.elasticsearch_enabled` | Operational | `true` | Primary ES backend | [ADR-0092](0092-search-engine-elasticsearch-primary.md) |
| `search.postgres_fts_fallback_enabled` | Operational | `true` | Emergency fallback when ES unavailable | [ADR-0092](0092-search-engine-elasticsearch-primary.md) |
| `search.relevance_algorithm.<entity>` | Experiment | `default` | Per-entity relevance algorithm A/B (default vs learning-to-rank) | [ADR-0092](0092-search-engine-elasticsearch-primary.md) |

#### Booking service flags (`sportlegion_booking`)

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `booking.new_endpoints_dark_launch.<endpoint>` | Release | `false` | Dark-launch new API surfaces before public availability | [ADR-0036](0036-api-versioning-and-deprecation.md) |
| `booking.expand_contract.<migration_name>` | Operational | per migration phase | Read-preference toggle during expand-contract migrations | [ADR-0007](0007-migration-safety-policy.md), [ADR-0046](0046-dto-layering-and-mapping.md) |
| `booking.tier3_skill_verification_required` | Operational | `true` | Tier-3 sports require trainer-verified skill | [ADR-0066](0066-class-capacity-waitlist-skill-levels.md), [ADR-0061](0061-sport-catalog.md) |
| `booking.disable_new_bookings` | Operational | `false` | Maintenance-window kill switch (existing bookings continue) | [ADR-0006](0006-fail-open-for-auxiliary-systems.md) |
| `booking.tenant_provisioning_enabled` | Operational | `true` for platform admins | Self-service tenant provisioning gate | [ADR-0073](0073-multi-tenancy-organization.md) |

#### Payments service flags (`sportlegion_payments`)

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `payments.provider.stripe_enabled` | Operational | per environment | Provider availability toggle | [ADR-0015](0015-payment-provider-abstraction.md) |
| `payments.provider.cashfree_enabled` | Operational | per environment | Provider availability | [ADR-0015](0015-payment-provider-abstraction.md) |
| `payments.provider.razorpay_enabled` | Operational | per environment | Provider availability | [ADR-0015](0015-payment-provider-abstraction.md) |
| `payments.subscription.stripe_enabled` | Release | progressive per Phase 11 | Subscription lifecycle on Stripe Subscriptions | [ADR-0068](0068-subscription-billing.md) |
| `payments.disable_new_charges` | Operational | `false` | Kill switch — pause all new payment intents during incident | mandatory kill-switch surface |

#### Notifications service flags (`sportlegion_notifications`)

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `notifications.channel.<channel>_enabled` | Operational | per channel rollout | Per-channel adapter toggles (email, SMS, push, voice IVR, WhatsApp Business, Messenger, iMessage) | [ADR-0057](0057-multi-messenger-ingress.md), [ADR-0096](0096-push-notification-fallback.md) |
| `notifications.template.<template_id>.version` | Operational | latest stable | Pin a notification template to a specific version | template versioning |
| `notifications.dispatch_paused_for_tenant.<tenant_id>` | Operational | `false` | Tenant-scoped notification suspension (legal hold, abuse) | [ADR-0073](0073-multi-tenancy-organization.md) |

#### Wearables flags (`sportlegion_booking` integration)

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `wearables.provider.<provider>_enabled` | Release | per provider rollout | Strava / Garmin / WHOOP / Polar progressive enablement | [ADR-0064](0064-wearables-integration.md) |
| `wearables.recommendation_by_recovery_enabled` | Experiment | `false` initially | AI-driven recovery-based class recommendation A/B | [ADR-0064](0064-wearables-integration.md) |

#### Multi-tenant flags (cross-cutting)

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `tenancy.rls_enforcement_enabled` | Operational | `true` | Postgres RLS policy enforcement (kill switch only for emergencies) | [ADR-0075](0075-row-level-security.md) |
| `tenancy.regional_routing_enabled` | Release | `false` in MVP, activates Phase B | Regional sharding by `User.home_region` | [ADR-0087](0087-multi-region-data-residency.md) |

#### Bot service flags (`sportlegion_bot`)

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `bot.messenger.<platform>_adapter_enabled` | Release | per phase | WhatsApp Business / Messenger / iMessage adapter rollout | [ADR-0057](0057-multi-messenger-ingress.md) |
| `bot.twilio_gateway_enabled` | Operational | `false`; activates per omnichannel rubric | Escape-hatch gateway | [ADR-0059](0059-omnichannel-messenger-gateway.md) |

#### Realtime service flags (`sportlegion_realtime`)

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `realtime.persistent_connection_registry_enabled` | Release | `false` | Activate optional `sportlegion_realtime_db` connection persistence | [ADR-0072](0072-database-per-service.md) |

#### Warehouse / data platform flags

| Flag | Type | Default | Purpose | Source ADR |
|---|---|---|---|---|
| `warehouse.reverse_etl.<dag_name>_enabled` | Operational | per DAG | Per-DAG kill switch for reverse-ETL pipelines | [ADR-0085](0085-airflow-data-pipeline-orchestration.md) |
| `warehouse.ml.<model>_retraining_enabled` | Operational | `false` until corpus large enough | ML retraining DAG enabled per model | [ADR-0085](0085-airflow-data-pipeline-orchestration.md), [ADR-0040](0040-fine-tuning-strategy.md) |

This inventory grows organically — every new ADR introducing a switchable behaviour adds to it.

### Progressive delivery pattern

Standard rollout pattern for a new feature:

1. **Ship dark** — code lands behind a flag defaulted to `false`. Production exercises the code path only for internal accounts.
2. **Canary rollout** — 1% of external users, 24-hour observation. Metrics watched per [ADR-0032](0032-slo-and-error-budget-policy.md) SLOs plus feature-specific metrics.
3. **10%** — 24 to 72 hours. Error-budget burn rate monitored.
4. **50%** — 24 to 72 hours.
5. **100%** — after a stable window at 50%.
6. **Removal** — typically 2-4 weeks after 100%, flag deleted, old code path removed.

Any step can be paused or reverted with a flag toggle; toggle effect propagates to every app process within the 15-second SDK cache window.

### Observability

- `feature_flag_evaluation_total{flag, variant, user_segment}` — Prometheus counter.
- `feature_flag_evaluation_duration_seconds` — histogram.
- Grafana dashboard per flag during its rollout: SLO burn rate filtered by flag variant (treatment vs control), plus feature-specific success metrics.
- Langfuse events ([ADR-0024](0024-multi-provider-chat-model-router.md)) include flag variant as a span attribute where relevant.

## Consequences

**Easier:**

- A deploy that turns out to be broken can be reverted without a rollback: flip the flag. Rollback of the image is still available, but is rarely the first move.
- Progressive delivery is the default for non-trivial change, not a special-case exercise.
- Audit trail of "who turned this on and when" exists for every risky behaviour.
- Experimentation is a real capability, not a dream.

**Harder:**

- Adding flags adds a real infrastructure dependency (Unleash server) which must itself be highly available and monitored. Fail-static keeps traffic serving through an outage but cuts the other way for kill switches — which is exactly why the second tier is mandatory rather than optional.
- Flag creep is a real failure mode. The cleanup policy is load-bearing; without enforcement, the flag list grows without bound.
- Every new flag is a branch in the code; branches multiplicatively grow test surface. Discipline: retire flags promptly.
- The 15-second SDK cache means a flag toggle takes up to 15 seconds to propagate. For true instant kill switches (security incident), the SDK is bypassed and Unleash is queried directly by an operational tool — and when Unleash itself is the thing that is down, the env-var / Vault second tier is the path that actually works.

## Alternatives considered

### No formal flag system, flags in env config

Cheap. Fails when a flag needs to be flipped faster than a redeploy. Fails for percentage rollouts. Fails for experimentation. Fails audit. OK for one or two very-long-lived toggles; inadequate as the primary mechanism.

### Homemade flag service (Postgres table + REST API)

Sounds easy, actually carries hidden cost: consistent-hashing evaluation, SDK-style local caching, audit, segment targeting. Reinvents Unleash one commit at a time. Rejected as effort without differentiation.

### Managed SaaS (LaunchDarkly, Flagsmith Cloud)

Excellent products, recurring cost, adds a vendor dependency on a cross-cutting concern. For commercial deployments the right answer; here a flag evaluation sits on every request path, and a third-party dependency in that position couples request latency and availability to a vendor the self-hosted Unleash keeps out of the loop.

### Config-management integration (Consul, etcd KV)

Reuses existing infrastructure (we have etcd via [ADR-0019](0019-postgres-ha-patroni-etcd.md)). Possible, but etcd is a consensus store, not a flag evaluation engine — no segment targeting, no percentage rollout. Over-weighting one infrastructure component for a purpose it wasn't designed for.
