# Roadmap

> Forward-looking plan for SportLegion. Each phase is self-contained: the system is functionally coherent at the end of each one, and the next phase is a capability layer on top. Dates are deliberately absent — this is a reference architecture, so the cadence is driven by working sessions rather than releases.

The living state of each phase lives in GitHub Issues (labelled by phase). This document is the narrative.

## Current state

Architecture pass complete: 118 ADRs, full DESIGN.md and ARCHITECTURE.md, AGENTS.md for AI coding agents, prompt-versioning scaffold, Mermaid diagrams. Repository structure with nine Python service modules, `pyproject.toml` with nine dependency extras, lint/type/test tooling, bilingual documentation. No runtime code has landed yet — this is the architecture-first phase reaching its natural end.

## Phase 0 — Platform foundation

Goal: the platform substrate every service depends on — three-host hardware bootstrap, encrypted mesh, secrets management, internal PKI, observability skeleton — running locally and in CI, **before** any application service consumes them.

- **Three peer-class hosts** provisioned per [ADR-0086](adr/0086-capacity-planning-baseline.md) (8 vCPU / 32 GB RAM / 400 GB NVMe / 32 TB bandwidth each) in EU / Americas / APAC regions; **EU is primary** per [ADR-0087](adr/0087-multi-region-data-residency.md). Hardware tier-jump path documented.
- **mdadm software RAID 1** on each host across two NVMe drives per [ADR-0091](adr/0091-disk-reliability-raid1.md); alerting on `node_md_state` from Prometheus node_exporter.
- **WireGuard mesh** on `10.0.0.0/24` between the three hosts per [ADR-0089](adr/0089-wireguard-mesh-network.md); per-peer keys, PSKs for defence-in-depth, `wireguard_exporter` metrics; public-WAN ports for infrastructure protocols (Postgres, etcd, Vault, RabbitMQ) firewalled closed.
- **HashiCorp Vault three-node Raft cluster** per [ADR-0077](adr/0077-secrets-management-vault.md), auto-unseal via Transit seal against a separate seal-Vault instance (itself Shamir-unsealed by hand), on WireGuard internal addresses.
- Vault secret engines: KV v2, Database (dynamic Postgres credentials), PKI (`pki/internal/sportlegion-internal` for inter-host mTLS), Transit (column encryption).
- AppRole auth backend with per-service policies; Vault Agent sidecar template handles auth, token renewal, secret templating.
- **etcd 3-node cluster** on WireGuard mesh, tuned heartbeat (500ms) + election timeout (5s) for cross-continent latency per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md).
- **Patroni 4.1.2** installed on each host; etcd watch API verified for leader-discovery propagation < 100ms.
- **HAProxy + keepalived/VIP** on each host per [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md): two HAProxy instances per host with floating VIP; configuration validated by chaos-killing primary HAProxy and verifying VIP failover.
- Cloudflare Tunnel daemon configuration for hidden services (Vault UI, etc.).
- OpenTelemetry Collector deployed as host-level sidecar per [ADR-0018](adr/0018-opentelemetry-collector.md).
- Loki + Prometheus + Jaeger + Grafana stack, provisioned via `ops/grafana/` configs.
- `docker-compose.dev.yaml` brings up the platform substrate locally for development; production-parity testing of WireGuard mesh + HAProxy via lightweight VMs.

Exit criterion: three peer-class hosts running on RAID 1 disks, connected by WireGuard mesh, with Vault Raft + etcd + Patroni + HAProxy/keepalived all operational; chaos-test of "kill primary HAProxy on Host A" succeeds with VIP failover < 5s; a developer can write a secret to Vault from any host and read it back from any other.

## Phase 1 — Booking service foundation with multi-tenancy

Goal: a booking service that starts, serves `/health`, and runs migrations cleanly against a testcontainer Postgres. Schema for the entire baseline domain, **multi-tenant from day zero**.

- Configuration via `pydantic-settings` with `SPORTLEGION_BOOKING_*` env prefix; secrets read via Vault Agent-templated files.
- Async SQLAlchemy engine with explicit pool parameters; PgBouncer-sidecar pool per [ADR-0072](adr/0072-database-per-service.md).
- Alembic baseline migrations covering the full booking-side domain model from [DESIGN](DESIGN.md), all with `tenant_id` columns: `tenant`, `tenant_domain`, `users`, `external_identities`, `role_membership`, `refresh_tokens`, `locations`, `sport`, `service`, `facility_session_price`, `trainer`, `trainer_service`, `time_off`, `bookings`, `payments` (reference rows), `audit_logs`, plus `btree_gist` extension and exclusion constraints. Migration is idempotent per [ADR-0007](adr/0007-migration-safety-policy.md).
- **Row-Level Security policies** per [ADR-0075](adr/0075-row-level-security.md) on every business table, enforcing tenant isolation at the database layer. Migration helper macro for uniform policy application.
- **Soft-delete columns** (`deleted_at`, `deleted_reason`, `deleted_by`) on eligible entities per [ADR-0074](adr/0074-soft-delete-pattern.md), with partial-index uniqueness (`UNIQUE (tenant_id, lower(email)) WHERE deleted_at IS NULL`).
- Sport-catalog seed migration covering all Summer Olympic, Winter Olympic, region-popular, and cross-cutting fitness modalities per [ADR-0061](adr/0061-sport-catalog.md), with `name_i18n` populated for `en-US`, `fr-FR`, `de-DE`, `it-IT`, `hi-IN` (+ `ru-RU` for the diaspora). Sport is **not tenant-scoped**.
- Default-tenant fixture seed — `tenant 'default'` with deterministic UUID for development and integration tests.
- `/health/live` and `/health/ready` endpoints with differentiated semantics.
- First integration tests against a testcontainer Postgres: migration runs, RLS policies apply, an empty query against each table succeeds, the exclusion constraint rejects an overlapping booking, the sport seed loads cleanly, **a cross-tenant query returns zero rows even with raw SQL**.
- `structlog` configured with the payload sanitiser from [ADR-0012](adr/0012-log-payload-sanitisation.md) and `trace_id` + `tenant_id` injection.
- Nginx-sidecar config for booking per [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md): TLS termination, Cloudflare-IP allowlist, real-IP forwarding, upstream Uvicorn workers, mTLS towards other sidecars.
- Makefile with `up`, `test`, `lint`, `fmt`, `migrate svc=booking`.

Exit criterion: `make up` starts the platform substrate + booking; `make test` runs unit and integration tests green including tenant-isolation tests; a reviewer can clone and run in under 10 minutes.

## Phase 2 — Domain layer and availability

Goal: booking lifecycle is implementable end-to-end against the database, without any HTTP yet.

- SQLAlchemy models for every Phase-1 table, with tenant-aware base query class.
- Booking enum with all seven statuses (`DRAFT`, `HOLD`, `CONFIRMED`, `CANCELLED`, `EXPIRED`, `COMPLETED`, `NO_SHOW`).
- `BookingService` implementing the state machine. Transitions are unit-tested in isolation and integration-tested against the exclusion constraint per [ADR-0004](adr/0004-booking-conflict-detection.md).
- `AvailabilityService` computing free slots over `(working_hours − time_off − existing_bookings)`. Redis-backed caching with the TTL from [ADR-0008](adr/0008-timing-and-ttl-constants.md), keyed by `(tenant_id, trainer_id, date)`. Fail-open on Redis outages per [ADR-0006](adr/0006-fail-open-for-auxiliary-systems.md).
- `PriceCalculator` as a Protocol with a `SimplePriceCalculator` implementation per [ADR-0009](adr/0009-pricing-model.md).
- Celery Beat job `expire_holds` running every 60 seconds.
- DTO layering per [ADR-0046](adr/0046-dto-layering-and-mapping.md): RequestDTO / DomainModel / ResponseDTO with hand-written mappers.
- Property-based tests with Hypothesis on availability slot calculation, timezone boundaries, and tenant isolation.

Exit criterion: a test creates a tenant, sets RLS context, creates a user, creates a booking draft (1:1 personal-format), transitions to hold, transitions to confirmed, and the availability service correctly reflects the new state at each step.

## Phase 3 — Authentication, public catalog API, service-identity issuance

Goal: the API a future web frontend could integrate against. Auth, public read, user self-service. **Service-identity JWT issuance** via Vault for inter-service calls.

- JWT access and refresh token flow per [ADR-0014](adr/0014-auth-jwt-rotation.md), including reuse detection and `argon2id` password hashing. JWT carries `tnt` claim per [ADR-0073](adr/0073-multi-tenancy-organization.md).
- Auth endpoints: `/v1/auth/register`, `/v1/auth/login`, `/v1/auth/refresh`, `/v1/auth/logout`, `/v1/auth/telegram`.
- **Tenant resolution** from request hostname for unauthenticated routes (`dynamo.sportlegion.com` → tenant `dynamo`); cached in Redis.
- Self-service endpoints: `/v1/me`, `/v1/me/bookings`, `/v1/me/export`, `/v1/me` DELETE with soft-delete + GDPR-erasure scheduling per [ADR-0074](adr/0074-soft-delete-pattern.md).
- Public catalog: `/v1/sports`, `/v1/locations`, `/v1/services`, `/v1/trainers`, `/v1/availability/slots`.
- **Service-identity JWT issuer** in booking via Vault JWT secret engine per [ADR-0080](adr/0080-service-to-service-auth.md). Booking auth middleware accepts both user and service tokens uniformly.
- Middleware: CORS (env-driven whitelist), RateLimit (slowapi + Redis), RequestID, structured logging, payload sanitiser, security headers per [ADR-0039](adr/0039-web-security-posture.md).
- Global error handler producing RFC 7807 Problem Details.
- API versioning per [ADR-0036](adr/0036-api-versioning-and-deprecation.md): all endpoints under `/v1/`, deprecation headers wired up.
- Schemathesis contract tests against the OpenAPI spec in CI.

Exit criterion: a reviewer can `curl` through registration, authentication, catalogue browsing, and a full 1:1 booking flow against a local stack within a single tenant, with cross-tenant attempts rejected.

## Phase 4 — Admin surface and audit

Goal: administrative tooling for tenant operators. (Payment-provider stubs move to Phase 5 — see below.)

- Admin endpoints under `/v1/admin/*`: locations, services, sports, trainers, bookings, time-off, **tenant-administration** (suspend/reactivate/delete tenant, manage tenant_domain). Role check via `RoleMembership` (`TENANT_ADMIN`, `SUPER_ADMIN`) and `platform_admin` for cross-tenant ops.
- SQLAdmin Phase A per [ADR-0044](adr/0044-admin-panel-sqladmin-mvp.md) — generated CRUD on catalog entities, tenant-scoped views, audit hook.
- Audit-log middleware writing a row per admin mutation per [ADR-0011](adr/0011-interaction-log-vs-audit-log.md), with `tenant_id` scoping.
- Idempotency on every payment-adjacent POST per [ADR-0005](adr/0005-idempotency-via-sha256-keys.md).

Exit criterion: a tenant admin can log in, create a location, add services and trainers within their tenant, see the audit log of their actions; cross-tenant queries are blocked.

## Phase 5 — Payments service

Goal: `sportlegion_payments` extracted as a dedicated service per [ADR-0071](adr/0071-service-decomposition-nine-services.md). Payment-provider integration with PCI-isolated compliance scope.

- New module `sportlegion_payments/` with FastAPI app, config, Alembic for `sportlegion_payments_db` per [ADR-0072](adr/0072-database-per-service.md).
- Schema: `payment_intents` (append-only state log), `webhook_events` (idempotency), `subscriptions` (placeholder for Phase 11).
- `PaymentProvider` Protocol and the full stub skeleton for Stripe, Razorpay, Cashfree per [ADR-0015](adr/0015-payment-provider-abstraction.md). Only `MockPaymentProvider` is implemented.
- HTTP API `POST /v1/payment-intents` consumed by booking via service-identity JWT (scope `booking:payments:write`).
- Webhook endpoints `/v1/hooks/{provider}` with per-provider signature verification.
- Payment events publishing to RabbitMQ (`payment.received`, `payment.failed`, `payment.refunded`) per [ADR-0078](adr/0078-inter-service-event-taxonomy.md).
- Booking subscribes to `payment.events` and updates `Booking.status` on confirmation.
- Vault Transit encryption for any sensitive payment metadata.
- Nginx-sidecar config for payments.

Exit criterion: a 1:1 booking can reach `CONFIRMED` through the payments service via mock payment provider; webhook idempotency verified; payment-events flow into booking via RabbitMQ.

## Phase 6 — Notifications service

Goal: `sportlegion_notifications` as a dedicated fan-out delivery service per [ADR-0071](adr/0071-service-decomposition-nine-services.md).

- New module `sportlegion_notifications/` with FastAPI app, config, Alembic for `sportlegion_notifications_db`.
- Schema: `templates` (Jinja-templated, versioned, soft-deletable), `deliveries` (append-only delivery log), `bounces`, `opt_outs`.
- RabbitMQ consumer subscribing to `booking.events`, `payment.events`, `subscription.events`, `wearable.events`, `human.handoff.requested` per [ADR-0078](adr/0078-inter-service-event-taxonomy.md).
- Channel adapters: stub `MockEmail`, stub `MockSMS`, stub `MockPush` for MVP. Real integrations (FCM, APNs, SendGrid, Twilio, WhatsApp Business) deferred until specific phases need them.
- Per-platform messaging-window enforcement per [ADR-0057](adr/0057-multi-messenger-ingress.md) (placeholder for Phase 13 WhatsApp Business via BSP adapter).
- Idempotency on every consumer via `processed_events` table.
- Notifications event publication (`notification.scheduled`, `notification.sent`, `notification.bounced`) for warehouse consumption later.
- HTTP admin API for tenant admins to manage their templates.
- Nginx-sidecar config.

Exit criterion: a `booking.confirmed` event in RabbitMQ fans out to a notification delivery (mock channel) recorded in `deliveries`; bounce / opt-out flows work; `notification.events` flow downstream.

## Phase 7 — Multi-messenger ingress (Telegram first)

Goal: conversation-driven booking through Telegram with the abstraction in place to add more messengers.

- aiogram 3 skeleton with the Telegram webhook flow per [ADR-0047](adr/0047-telegram-webhook-ingress.md).
- `MessengerAdapter` Protocol per [ADR-0057](adr/0057-multi-messenger-ingress.md) with the Telegram adapter as the first implementation.
- Idempotency cache in Redis — the bot service holds no relational store per [ADR-0072](adr/0072-database-per-service.md).
- FSM state on shared Redis with a 24-hour TTL, falling back to `MemoryStorage` on Redis unavailability per [ADR-0006](adr/0006-fail-open-for-auxiliary-systems.md).
- API client (`httpx.AsyncClient`) with automatic JWT refresh and Redis-cached tokens keyed by `(provider, external_user_id)`.
- Bot fetches its own service-identity JWT from Vault (when acting on behalf of unauthenticated webhook validation only).
- Full booking flow: location → sport → service → trainer → date → slot → confirm.
- Bot subscribes to user-targeted notifications via HTTP from `sportlegion_notifications`.
- Interaction log middleware writing to a `interactions` Redis stream (booking pulls into its `interactions` Postgres table on schedule per [ADR-0011](adr/0011-interaction-log-vs-audit-log.md), with fail-open semantics).
- Per-platform rate limiter wrapping outbound API calls.

Exit criterion: a Telegram account talks to a staging bot and completes a 1:1 booking end-to-end; the user receives a notification; interaction log shows every step.

## Phase 8 — AI assistant (RAG baseline)

Goal: a grounded RAG service answering questions about the sport-catalog corpus. Tenant-isolated by Qdrant collection.

- LangChain + LangGraph pipeline per [ADR-0016](adr/0016-rag-as-langgraph-stategraph.md), [ADR-0022](adr/0022-langchain-langgraph-role-split.md).
- Multi-agent decomposition (Retrieval / Synthesis / Safety) per [ADR-0028](adr/0028-multi-agent-role-decomposition.md).
- Qdrant **per-tenant collections** with multi-vector + filterable HNSW per [ADR-0051](adr/0051-qdrant-usage-patterns.md). OpenAI text-embedding-3-large with MRL truncation tiers.
- Prompt versioning via filesystem with frontmatter per [ADR-0048](adr/0048-prompt-versioning-and-lifecycle.md).
- Multi-provider model router per [ADR-0024](adr/0024-multi-provider-chat-model-router.md) with pinned snapshots per [ADR-0049](adr/0049-ai-model-version-pinning.md).
- Structured output as default per [ADR-0025](adr/0025-structured-output-default.md).
- Few-shot examples in PostgreSQL, fetched per LLM call and seeded by an idempotent Alembic data migration, per [ADR-0027](adr/0027-few-shot-examples-as-versioned-files.md).
- Read-only tools per [ADR-0026](adr/0026-tool-calling-scope-and-injection-defense.md): `lookup_service`, `availability_check`, `lookup_trainer`, `location_details`, called via service-identity JWT (scope `catalog:read`).
- Ingestion pipeline via RabbitMQ per [ADR-0017](adr/0017-rabbitmq-event-bus.md) and `corpus.events` per [ADR-0078](adr/0078-inter-service-event-taxonomy.md).
- Cohere reranker primary + BGE fallback per [ADR-0043](adr/0043-reranker-cohere-with-bge-fallback.md).
- Self-RAG critic loop (feature-flag-gated, off for first 30 days) per [ADR-0050](adr/0050-self-rag-critic-loop.md).
- Circuit breakers on OpenAI and Qdrant; Moderation API pre- and post-check.
- Langfuse callback handler for per-generation observability.
- Seed corpus of class descriptions, training-program summaries, contraindications, and recovery notes for the default tenant in English (plus the primary launch locales fr-FR / de-DE / it-IT / hi-IN, and Russian for the diaspora).

Exit criterion: a bot user can ask a question in either locale, receive a grounded answer with source attribution and (for safety-tier categories) a disclaimer; the full generation appears in Langfuse; cross-tenant retrieval is impossible.

## Phase 9 — Class capacity, waitlist, skill levels

Goal: group and mini-group session formats are first-class — capacity-enforced, waitlist-managed, skill-gated.

- `class_instance` table with atomic `confirmed_count` per [ADR-0066](adr/0066-class-capacity-waitlist-skill-levels.md).
- Group / mini-group / pair / self-led format support via `Service.format_code` per [ADR-0062](adr/0062-session-formats.md).
- `waitlist_entry` table with promotion flow + 30-minute TTL. Celery Beat job for promotion-expiry sweeping.
- `user_sport_skill` table with self-report + trainer-verification path. Booking-time skill check with three blocking outcomes.
- Tier-3 skill verification mandatory for combat sports / Olympic weightlifting / equestrian per [ADR-0061](adr/0061-sport-catalog.md).
- Cancellation policies per service.
- AI Skills extension: `find_class_with_capacity`, `verify_skill_level_match` per [ADR-0052](adr/0052-ai-skills-above-tools.md).

Exit criterion: a popular yoga class fills up; waitlist promotion works; Tier-3 skill gating blocks unverified bookings.

## Phase 10 — Resource booking (courts, lanes, racks, machines, rooms)

Goal: self-led access to physical assets — bookable independently of trainers.

- `resource` table with closed `resource_kind` enum + `sport_compatibility[]` per [ADR-0067](adr/0067-equipment-and-resource-booking.md).
- `resource_booking` table with EXCLUDE constraint on buffered range.
- Shared-capacity resources via `resource_slot` with atomic counter.
- Fungible-resource booking flow ("any free squat rack").
- Cross-coupling: `Service.default_resource_id` for class instances using the same physical asset.
- AI Skills: `book_resource_self_led`, `find_court_for_partner_match`.

Exit criterion: tennis court reservation works with buffer; self-led Studio reservation blocks parallel scheduled-class bookings.

## Phase 11 — Memberships and recurring billing

Goal: drop-in plus monthly and yearly subscription products. Subscription handling lives in `sportlegion_payments`.

- `membership_plan` and `membership` tables in booking_db per [ADR-0063](adr/0063-visit-and-membership-pricing.md). Pre-existing `membership` (role) renamed to `role_membership` via expand-contract migration.
- Atomic visit-counter increment for capped plans.
- Membership pause flow with `max_pause_days_per_year` cap.
- `SubscriptionProvider` Protocol implemented in `sportlegion_payments` per [ADR-0068](adr/0068-subscription-billing.md). Stripe Subscriptions implementation (cards + SEPA Direct Debit across the 3 EU locations); Razorpay and Cashfree stub implementations.
- Subscription webhook handlers in payments for Stripe lifecycle events; idempotent.
- `subscription.events` stream from payments to booking + warehouse + notifications.
- Stripe Customer Portal integration (restricted to payment-method updates + invoice history).
- Custom UI (in admin) for pause / cancel / plan-change with policy enforcement.
- Daily reconciliation job in payments comparing provider state vs `Membership.status`.
- AI Skills: "do I have visits left this month?" answered via `get_user_membership_status`.

Exit criterion: subscription lifecycle works end-to-end (signup → covered booking → pause → resume → cancel-with-notice).

## Phase 12 — OAuth identity providers

Goal: international users sign in with the providers they actually use.

- OAuth providers per [ADR-0058](adr/0058-oauth-identity-providers.md): Google, Apple, Yandex, Telegram Login, WhatsApp Business.
- `external_identities` table extended with `provider_kind ∈ {oauth, messenger}` discriminator.
- Identity-linking flow: same email across providers requires active session of original (no auto-merge).
- Step-up auth for sensitive operations: re-auth via the original provider.
- Per-provider config in `ops/config/oauth_providers.yaml` with toggleable enables.
- New OAuth flows respect `tnt` claim — registration via OAuth on `dynamo.sportlegion.com` lands the user under tenant `dynamo`.

Exit criterion: French / Indian / Russian / Apple users can sign in with their provider, all under the correct tenant.

## Phase 13 — Multi-messenger expansion

Goal: native adapters beyond Telegram for the geographies we operate in.

- WhatsApp Business Channel adapter (Mumbai) per [ADR-0057](adr/0057-multi-messenger-ingress.md).
- Telegram Bot API adapter.
- Facebook Messenger adapter.
- iMessage Business Chat adapter.
- Notifications service grows real channel adapters (WhatsApp Business via BSP, MSG91 SMS, Exotel voice) replacing Phase 6 stubs.
- Per-platform messaging-window enforcement (Messenger 24h, WhatsApp Business templates, iMessage user-initiated).
- Twilio Conversations gateway as escape hatch per [ADR-0059](adr/0059-omnichannel-messenger-gateway.md) — single adapter, multiple sub-channels (SMS, webchat, future WhatsApp if required).

Exit criterion: WhatsApp Business / iMessage users complete bookings end-to-end with native notifications.

## Phase 14 — Wearables integration

Goal: Strava / Garmin / WHOOP / Polar data feeds AI personalisation and trainer dashboards.

- `WearableAdapter` Protocol per [ADR-0064](adr/0064-wearables-integration.md). Strava + Garmin + WHOOP + Polar adapters at minimum scope.
- `wearable_account` / `wearable_activity` / `wearable_readiness` tables with tenant-scoping. Tokens encrypted via Vault Transit per [ADR-0077](adr/0077-secrets-management-vault.md).
- One-time disclosure consent UI before first connection; recorded `consent_version`.
- Pull-via-webhook + scheduled-poll backstop every 6 hours.
- AI tools: `get_user_recent_activities`, `get_user_readiness_today`, `get_user_sleep_last_night`, `get_user_training_load_7d`.
- AI Skill: `recommend_class_by_recovery`.
- Notifications: subscribe to `wearable.events` for low-readiness recommendations.
- Trainer-side briefing card.
- `DELETE /v1/me/wearables/{provider}` with provider-side revocation within 60s SLA.

Exit criterion: a user connects Garmin; activities pull in; AI references readiness in recommendations; disconnect → tokens revoked at Garmin side.

## Phase 15 — Workout programming

Goal: trainers run structured programs with sets / reps / RPE / tempo logging.

- Three-layer schema per [ADR-0065](adr/0065-workout-programming-model.md): global `exercise` library + tenant-scoped `program_template` + `user_program` → `scheduled_session` → `session_exercise` → `session_set`.
- `metric_kind` discriminator with per-kind CHECK constraints.
- Exercise library seed (~200 movements).
- Program-template builder UI (custom web-admin Phase B per [ADR-0044](adr/0044-admin-panel-sqladmin-mvp.md)).
- Coach session-side fast logging UI.
- Wearables-coupling job: heuristic match of `wearable_activity` rows to `scheduled_session`.
- Materialised metrics: estimated 1RM (Epley), training load, volume per muscle group per week.
- AI tools: `get_user_active_program`, `get_user_recent_sessions`, `get_user_pr`, `get_user_training_load`, `get_program_template`.
- AI Skills: `analyse_training_load`, `suggest_program`, `summarise_progress`. Write-back via `ai_drafts` only.

Exit criterion: full coach workflow works end-to-end across tenants; AI-summarisation accurate.

## Phase 16 — Multimodal AI

Goal: voice-note transcription and image-input support land per [ADR-0060](adr/0060-multimodal-ai-capabilities.md).

- Voice transcription via OpenAI **GPT-Transcribe** ($0.0045/min), falling back to `gpt-4o-mini-transcribe` ($0.003/min) — not to `whisper-1`, which is both dearer and less accurate than the model it would be backing up, per [ADR-0060](adr/0060-multimodal-ai-capabilities.md).
- Vision input via multi-provider routing for form-check on lifts, exercise identification, parsing whiteboard programs.
- Privacy / biometric safeguards: no face-recognition, one-time disclosure consent on first face-image attachment.
- Image moderation pre-pass; fail-closed.
- Image generation deliberately deferred per [ADR-0060](adr/0060-multimodal-ai-capabilities.md).

Exit criterion: voice → booking flow; squat-photo form feedback flow; safety-reviewer disclaimers attached.

## Phase 17 — Search service with ElasticSearch as primary backend

Goal: `sportlegion_search` as a dedicated service per [ADR-0071](adr/0071-service-decomposition-nine-services.md). Sub-100ms catalog and admin search powered by ElasticSearch per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) (which supersedes [ADR-0056](adr/0056-search-infrastructure-admin-catalogue.md)).

- New module `sportlegion_search/` with FastAPI app, config, Alembic for `sportlegion_search_db` per [ADR-0072](adr/0072-database-per-service.md). The Postgres database holds search-service operational metadata (search-analytics, query-log, reindex-job state); the actual search indexes live in ElasticSearch.
- ElasticSearch 3-node cluster across the three peer-class hosts per [ADR-0086](adr/0086-capacity-planning-baseline.md) and [ADR-0089](adr/0089-wireguard-mesh-network.md). Discovery via WireGuard mesh internal addresses. Cluster membership established before service deployment.
- Per-tenant index strategy per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md): one ES index per (entity, tenant) pair (e.g. `sportlegion-services-{tenant_id}`, `sportlegion-trainers-{tenant_id}`).
- Per-locale analyzer configuration: `standard` for en-US, `french` (Snowball) for fr-FR, `german` (Snowball) for de-DE, `italian` (Snowball) for it-IT, Hindi Devanagari analyzer for hi-IN, and `russian` (Snowball) for ru-RU (diaspora).
- Index templates and ILM (Index Lifecycle Management) policies for shard / replica / retention defaults.
- Indexing pipeline: search consumes `service.events`, `trainer.events`, `booking.events` from RabbitMQ; bulk-indexes into the appropriate per-tenant ES indexes.
- Tenant lifecycle integration: on `tenant.created` event, search service creates the entity-indexes for that tenant; on `tenant.cancelled` (after grace period), deletes them.
- Bulk reindex job per tenant via REST API (admin endpoint) — pulls from `sportlegion_booking` and reindexes the entire tenant's catalog.
- Periodic reconciliation orchestrated by Airflow (Phase 24): compares ES document counts to Postgres source-of-truth; alerts on drift > 0.1%.
- Search API: `/v1/admin/search/{bookings|users|trainers|audit}`, `/v1/catalogue/services` with faceted aggregations (multi-bucket aggregations over sport_family, location, skill_level, price ranges).
- Postgres FTS retained in code as **legacy emergency fallback** only — kicks in if ES cluster is fully unavailable; queries via simple `ILIKE` / `pg_trgm` against `sportlegion_booking` data with degraded relevance and no facets. Toggle via feature flag.
- API authentication: tenant-scoped JWT (per [ADR-0073](adr/0073-multi-tenancy-organization.md)) determines which tenant's index is queried; client cannot specify tenant in URL.

Exit criterion: catalog search works sub-100ms p95 against ElasticSearch; per-tenant isolation verified by integration test; emergency fallback to Postgres FTS works if ES is shut down; reconciliation drift < 0.1%.

## Phase 17.5 — ElasticSearch federation (deferred)

Goal: cross-region ES federation via Cross-Cluster Replication (CCR) or Cross-Cluster Search (CCS) when Phase B/C regional sharding activates per [ADR-0087](adr/0087-multi-region-data-residency.md).

This phase is **deferred** until either of the triggers in [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) and [ADR-0087](adr/0087-multi-region-data-residency.md) becomes relevant:

- Phase B activates regional shards → per-region ES clusters with CCR
- Cross-region admin queries become bottleneck → CCS for global admin search
- One of the two conditions in [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) fires (a requirement that can only be met by patching ElasticSearch itself, or a needed capability turning out to sit behind ELv2) — migration to OpenSearch, budgeted as a reindex plus query-layer and client rewrite, not a swap

When triggered: deploy regional ES clusters; configure CCR follower indices for catalog data that needs global queryability; configure CCS for admin-global queries; update `sportlegion_search` to route by JWT `region` claim.

Exit criterion: regional ES clusters operational; tenant indexes isolated by region per data-residency policy; cross-cluster admin search returns aggregated results within p95 latency targets.

## Phase 18 — Internationalisation

Goal: catalog content and UI strings in English, with French / German / Italian / Hindi activated for the Paris / Berlin / Rome / Mumbai launches (plus Russian for the diaspora).

- Locale resolution helper per [ADR-0013](adr/0013-i18n-via-jsonb.md).
- All seed catalog entries populated for `en-US`, `fr-FR`, `de-DE`, `it-IT`, `hi-IN` (+ `ru-RU` for the diaspora).
- Number, date, and currency formatting through `babel` (INR uses Indian lakh/crore digit grouping — ₹1,49,900.00 — with two decimals like EUR and USD).
- Bot UI strings in `sportlegion_bot/i18n/{locale}.py`.
- Notifications templates in tenant-scoped table support per-locale variants.
- Indian tokeniser fallback for Postgres FTS.
- Tenant config carries `enabled_locales[]` list — tenants opt into the locales they need.

Exit criterion: switching locale swaps every user-visible string in bot, API, notifications.

## Phase 19 — Realtime service

Goal: `sportlegion_realtime` as a dedicated WebSocket / SSE service per [ADR-0071](adr/0071-service-decomposition-nine-services.md).

- New module `sportlegion_realtime/` with FastAPI app, websockets, config. Default Redis-only state; optional `sportlegion_realtime_db` only if persistent connection-registry proves necessary.
- WebSocket and SSE endpoints with JWT-on-upgrade authentication.
- Connection registry in Redis pub/sub for in-process fanout.
- Subscriptions to `booking.events`, `service.events`, `class.events` from RabbitMQ.
- HTTP-fetch to booking on connect (service-identity JWT, narrow scope) for initial state.
- Live availability stream, live class roster stream, live admin dashboard event stream.
- Per-tenant connection scoping.

Exit criterion: a client connects via WebSocket, subscribes to a class, sees live capacity updates as other users register / cancel.

## Phase 20 — Observability, resilience, operations

Goal: full telemetry pipeline and the operational tooling that makes incidents tractable across all nine services.

- OpenTelemetry instrumentation in every service per [ADR-0018](adr/0018-opentelemetry-collector.md): auto-instrumentation for FastAPI, SQLAlchemy, Redis, httpx, aiogram, aio-pika, websockets.
- Prometheus dashboards covering all nine services in `ops/grafana/`.
- Alertmanager with three-tier routing; runbooks in `docs/runbooks/` for every critical alert.
- SLOs and error-budget policy per [ADR-0032](adr/0032-slo-and-error-budget-policy.md), per-service.
- Load tests per [ADR-0030](adr/0030-load-testing-methodology.md) — baseline / stress / spike / soak / failover scenarios.
- Backup strategy (WAL-G / pgBackRest) per-database + documented restore drill.
- RabbitMQ queue-depth and outbox-relay lag monitoring; DLQ size alerting; `rabbitmq_cluster_partitions` alerted at any non-zero value.
- Vault audit log streaming to Loki.
- Cost-tracking integration per [ADR-0033](adr/0033-cost-model-methodology.md).

Exit criterion: a simulated outage of any service or shared store completes within RTO budget with the timeline visible in Grafana.

## Phase 21 — Active-active production topology

Goal: three peer-class hosts, three-continent deployment with HA across all nine services.

- **Three peer-class hosts** per [ADR-0086](adr/0086-capacity-planning-baseline.md): EU primary + Americas + APAC; identical specs and software stack on each.
- Patroni 4.1.2 + etcd 3-node full quorum per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md) (revised: no witness asymmetry — all three are full peers). **Synchronous replication** with `ANY 2` sync standbys per [ADR-0088](adr/0088-synchronous-replication-postgres.md) (RPO = 0). All databases under [ADR-0072](adr/0072-database-per-service.md) live in this cluster.
- Active-active application layer per [ADR-0031](adr/0031-active-active-application-deployment.md): all three hosts serve traffic for all nine services.
- WireGuard mesh per [ADR-0089](adr/0089-wireguard-mesh-network.md) carries all inter-host traffic; public-WAN ports for infrastructure protocols closed.
- HAProxy + keepalived/VIP per [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md) for application LB and DB-front primary discovery.
- PgBouncer on each Postgres host (clarified per [ADR-0072](adr/0072-database-per-service.md) revision); per-database / per-user pools.
- RAID 1 disk reliability per [ADR-0091](adr/0091-disk-reliability-raid1.md) on each host.
- Cloudflare in front of all public endpoints with geo-LB; Cloudflare Tunnel for internal services (Vault UI, Airflow webserver, Grafana).
- Single RabbitMQ cluster, one node per host, quorum queues with `queue-leader-locator = client-local` and `cluster_partition_handling = pause_minority` per [ADR-0079](adr/0079-rabbitmq-topology.md).
- MinIO site replication across the three hosts per [ADR-0045](adr/0045-object-storage-minio.md).
- Shared Redis cluster for cross-origin state (Sentinel-managed).
- Vault three-node Raft cluster spanning hosts per [ADR-0077](adr/0077-secrets-management-vault.md).
- ElasticSearch three-node cluster per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md).
- Feature flags via self-hosted Unleash per [ADR-0034](adr/0034-feature-flags-progressive-delivery.md).
- Secrets rotation pipeline per [ADR-0038](adr/0038-secrets-rotation-policy.md).
- GitHub Actions pipeline pushing to GHCR; rolling deploy via SSH per service per host with Patroni switchover before primary-host drain.
- Smoke test of deliberate primary-host failover; chaos drills for: HAProxy primary kill (VIP failover), Patroni primary kill (cluster failover), single-disk failure on RAID 1, WireGuard peer disconnect.

Exit criterion: deployment survives a controlled primary-host outage with the documented RTO ≤ 30s and RPO = 0 per [docs/quality-targets.md](quality-targets.md). Recovery runbook is one page. All chaos drills pass.

## Phase 22 — Warehouse foundation (CDC + ClickHouse + raw layer)

Goal: data platform foundation — CDC streams from every application database into a ClickHouse warehouse raw layer per [ADR-0082](adr/0082-warehouse-data-layers.md).

- New module `sportlegion_warehouse/` per [ADR-0071](adr/0071-service-decomposition-nine-services.md), with `debezium/`, `dbt/`, `airflow/` subdirectories.
- Alembic for `sportlegion_warehouse_metadata_db` (Airflow / dbt internal state).
- Debezium Connect deployment with connectors for each application database (booking, payments, notifications, search) per [ADR-0035](adr/0035-analytics-boundary-cdc.md).
- RabbitMQ `cdc.events` exchange with per-source routing keys per [ADR-0078](adr/0078-inter-service-event-taxonomy.md).
- ClickHouse cluster deployment with three-layer database structure: `sportlegion_warehouse_raw`, `_staging`, `_marts`.
- Raw-layer loader: subscribes to `cdc.events`, persists to `raw_*` tables in ClickHouse with metadata columns (`_cdc_op`, `_cdc_ts`, `_warehouse_ingested_at`).
- Event-stream snapshot loader: subscribes to `*.events`, persists to `raw_events_*` in ClickHouse.
- Reconciliation job: hourly compare row counts between source Postgres and raw ClickHouse, alert on drift > 0.1%.

Exit criterion: a write to booking_db is visible in raw ClickHouse within 30 seconds; row-count reconciliation passes.

## Phase 23 — Warehouse transformations (dbt)

Goal: full dbt project from raw to marts per [ADR-0084](adr/0084-dbt-warehouse-transformations.md), with star schema and SCD Type 2 per [ADR-0083](adr/0083-warehouse-star-schema-scd2.md).

- `sportlegion_warehouse/dbt/` project structure: `models/staging/`, `models/intermediate/`, `models/marts/`, `snapshots/`, `tests/`, `macros/`, `seeds/`, `analyses/`.
- dbt sources declaration referencing raw layer with freshness checks.
- Staging models for every raw table (deduplication, type normalisation, soft-delete handling, PII hashing, locale canonicalisation).
- Intermediate models for cross-cutting joins (`int_booking_with_payment_state`, `int_user_session_history`).
- Marts:
  - **Dimensions**: `dim_user`, `dim_user_cohort`, `dim_tenant`, `dim_location`, `dim_service`, `dim_trainer`, `dim_sport`, `dim_time`, `dim_membership_plan`, `dim_payment_provider`.
  - **Fact tables**: `fact_booking_lifecycle`, `fact_payment`, `fact_subscription_lifecycle`, `fact_class_attendance`, `fact_ai_query`, `fact_tool_call`, `fact_notification_delivery`, `fact_search_query`.
  - **Aggregates**: `agg_daily_revenue`, `agg_weekly_active_users`, `agg_monthly_retention_cohorts`.
- Snapshots for SCD Type 2 dimensions: `snapshot_user`, `snapshot_service`, `snapshot_trainer`, `snapshot_location`, `snapshot_tenant`, `snapshot_membership_plan`.
- Macros: `tenant_filter`, `soft_delete_filter`, `pii_hash`, `current_dim_lookup`.
- Tests: schema tests on every model, singular tests for cross-table invariants, dbt-utils + dbt-expectations packages.
- dbt docs build deployed to a static-host endpoint behind Cloudflare Zero Trust.
- CI: `dbt build --select state:modified+ --defer` against testcontainer ClickHouse.
- Initial Metabase / Grafana dashboards over marts.

Exit criterion: a product question ("which sport-family drives the highest yearly-membership conversion this quarter?") is answerable in Metabase against marts; dbt tests pass; SCD-2 history visible.

## Phase 24 — Airflow orchestration

Goal: full data-pipeline orchestration per [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md) — dbt scheduling, reverse-ETL, reconciliation, ML retraining, operational DAGs.

- Airflow webserver / scheduler / workers / triggerer deployed per [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md).
- CeleryExecutor with RabbitMQ broker (separate vhost `airflow`).
- Vault secrets backend for Airflow connections.
- Webserver behind Cloudflare Zero-Trust Access.
- DAG categories landing:
  - **Transformation**: `dbt_staging_hourly`, `dbt_marts_daily`, `dbt_snapshots_fast`, `dbt_snapshots_slow`, `dbt_test_30min`, `dbt_source_freshness_5min`.
  - **Reconciliation**: `reconcile_payments_oltp_vs_warehouse_hourly`, `reconcile_subscription_state_daily`.
  - **Reverse-ETL**: `push_high_value_users_to_notifications`, `push_at_risk_churn_to_marketing`. Calls go through service-identity JWT to consuming service APIs per [ADR-0080](adr/0080-service-to-service-auth.md).
  - **Operational**: `vacuum_warehouse_partitions_weekly`, `audit_log_archive_monthly`, `backup_metadata_db_daily`, `gdpr_anonymisation_daily` (anonymises soft-deleted users 30 days post-soft-delete per [ADR-0074](adr/0074-soft-delete-pattern.md)).
  - **ML retraining (placeholder)**: `retrain_churn_classifier_weekly`, `retrain_recommendation_model_daily`. Initial pipelines stub-only; real training deferred until corpus large enough.
- Airflow audit log streaming to Loki.
- Slack failure notifications for all production-critical DAGs.

Exit criterion: end-to-end data flow proven — write in booking → CDC → raw → staging → marts → reverse-ETL update in notifications, all orchestrated by Airflow with full observability; GDPR-anonymisation DAG correctly anonymises a soft-deleted test user after 30 days.

## Beyond Phase 24

Initiatives below are deliberately not on a current phase because they require either real traffic, real users, or commercial deployment to be meaningful.

- **Regional shard split (Phase B in DESIGN).** Activate `User.home_region` routing once enough non-EU regional traffic (US / India residents) justifies it; outbox-based catalog replication.
- **Full geo-split (Phase C in DESIGN).** Regional primary instances in APAC and US.
- **Real payment providers.** Implementing the `PaymentProvider` and `SubscriptionProvider` stubs against live Stripe, Razorpay, and Cashfree sandboxes.
- **Real notification channels.** Replacing notifications-service stubs with real FCM, APNs, SendGrid, Twilio, WhatsApp Business integrations end-to-end.
- **Class packs (10-pack / 20-pack visit modes).** Currently deferred per [ADR-0063](adr/0063-visit-and-membership-pricing.md).
- **Fine-tuned models.** Opt-in per use case per [ADR-0040](adr/0040-fine-tuning-strategy.md).
- **Image generation** (deferred per [ADR-0060](adr/0060-multimodal-ai-capabilities.md)).
- **DAST and live security testing.** OWASP ZAP scans against staging, red-team exercises.
- **Multi-agent debate enrolment.** The DebateGraph mechanism ([ADR-0054](adr/0054-multi-agent-debate.md)) — concrete enrolment per skill requires production data.
- **Web frontend.** First-party web client housed in a separate repository (`sportlegion_web`).
- **Native mobile app.** Required to unlock HealthKit (iOS) and Health Connect (Android) wearable integration paths.
- **Tenant-silo deployments for enterprise tier.** Dedicated infrastructure per high-value tenant per [ADR-0073](adr/0073-multi-tenancy-organization.md) optionality.
- **Service mesh adoption.** Re-evaluate per [ADR-0081](adr/0081-service-mesh-not-adopted.md) re-evaluation criteria — likely on K8s migration.
- **K8s migration itself.** Currently bare hosts per [ADR-0031](adr/0031-active-active-application-deployment.md); migration would unlock several deferred decisions.
- **Cross-cluster search federation.** Per-region ElasticSearch clusters with CCR/CCS, deferred per [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) until regional sharding under [ADR-0087](adr/0087-multi-region-data-residency.md) makes a single stretched cluster the wrong shape.

## Keeping this document honest

Every completed phase ends with a CHANGELOG entry, relevant ADR updates (Proposed → Accepted with revision history), and a short retrospective in the PR description of what was revised against the plan. If a phase is abandoned, its entry here is marked as such rather than deleted — the reasoning is part of the record.
