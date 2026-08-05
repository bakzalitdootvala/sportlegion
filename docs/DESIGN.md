# System Design

**Language:** English · [Русский](DESIGN.ru.md)

> The domain model, key invariants, data flows, and evolution roadmap for SportLegion — a **reference architecture for a multi-regional, multi-tenant SaaS platform** operating under three regulatory regimes. For the runtime topology, see [ARCHITECTURE](ARCHITECTURE.md). For individual design choices and their trade-offs, see the [ADR index](adr/). For why the constraints are the shape they are, see [README §The constraints are chosen, not inherited](../README.md#the-constraints-are-chosen-not-inherited).

## Problem statement

SportLegion is a **multi-tenant SaaS platform for operators of sport-facility networks**. Each customer of the SaaS — referred to as a **tenant** — is an organisation running one or more gyms / sport facilities. The reference launch tenant operates 15 gyms across 5 cities in 5 countries:

- **Paris, France** — 3 gyms
- **Berlin, Germany** — 3 gyms
- **Rome, Italy** — 3 gyms
- **Los Angeles, USA** — 3 gyms
- **Mumbai, India** — 3 gyms

Tenants are isolated from each other by design — operator "Forma Network" never sees operator "Atlas Network's" data, both at the application layer and at the database layer (via `tenant_id` columns + Postgres Row-Level Security per [ADR-0073](adr/0073-multi-tenancy-organization.md), [ADR-0075](adr/0075-row-level-security.md)).

Each tenant's customers book sessions with specific trainers, register for group classes, and reserve self-led access to courts, lanes, racks, and rooms. The system coordinates availability, session formats (1:1 / pair / mini-group / group / self-led), capacity, pricing, payments (drop-in + monthly + yearly memberships), wearables data ingestion, structured workout programming, and customer communication across **three time zones** (CET for Paris/Berlin/Rome, PT for LA, IST for Mumbai), **three currencies** (EUR, USD, INR), **nine Tier-1 locales** (`en-US`, `en-GB`, `fr-FR`, `de-DE`, `it-IT`, `es-ES`, `hi-IN`, `en-IN`, `ru-RU` — the full set and the reasoning behind each are in [ADR-0116](adr/0116-i18n-architecture.md)), and **two distinct payment ecosystems** (Stripe for EU+US, Razorpay+Cashfree for India with UPI AutoPay first-class).

The selection of geographies for the launch tenant is deliberate. Each country forces the architecture to handle a real concern that a single-country system would let us skip:

- Multiple currencies surface two independent classes of bug. **Float money** — solved by bigint minor units everywhere ([ADR-0009](adr/0009-pricing-model.md)), because binary floating point cannot represent a decimal fraction exactly and the error compounds across a price breakdown. **Hand-rolled formatting** — solved by never formatting a number outside `babel`, because digit grouping is not universal: `₹1,49,900.00` in `en-IN` groups in the Indian lakh system (2-2-3 from the right), against `$149,900.00` in `en-US` (3-3-3) and `1 500,00 €` in `fr-FR` with a different separator *and* a different decimal mark. An `f"{amount:,.2f}"` is wrong for one of the three currencies no matter which one it was written against.
- Non-Latin alphabets (Devanagari for Hindi) stress-test Unicode handling across database, API, messengers, and LLM prompts; Latin-1 supplements (German umlauts, French accents, Italian diacritics) exercise locale-aware case-folding and per-locale ElasticSearch analyzer chains ([ADR-0092](adr/0092-search-engine-elasticsearch-primary.md), [ADR-0116](adr/0116-i18n-architecture.md)).
- Disparate payment ecosystems (Stripe for EU+US, Razorpay+Cashfree for India with UPI AutoPay first-class) force a pluggable provider abstraction rather than a hard-coded integration ([ADR-0015](adr/0015-payment-provider-abstraction.md)); SEPA Direct Debit (mature across all three EU member states with per-country cultural defaults — Lastschrift in DE, prélèvement automatique in FR, SDD/RID in IT) adds a non-card rail alongside Stripe Subscriptions ([ADR-0068](adr/0068-subscription-billing.md)).
- International privacy regimes are first-class architectural concerns: **GDPR** for Paris/Berlin/Rome (one law, three supervisory authorities — CNIL/BfDI/Garante Privacy), **CCPA/CPRA** for LA, **DPDP Act 2023** for Mumbai. Three distinct breach notification SLAs (GDPR DPA 72h, CISA CIRCIA 72h, CERT-In 6h), three sets of data-subject-rights endpoints, three regulatory enforcement cultures ([ADR-0021](adr/0021-compliance-posture.md), [ADR-0098](adr/0098-dpdp-act-compliance-posture.md), [ADR-0099](adr/0099-multi-jurisdiction-breach-response.md)).
- Regionally-popular sports (**Pétanque** in France, **Faustball** in Germany, **Bocce** in Italy, **American Football** in the US, **Kabaddi** in India) force a properly-modelled sport catalog rather than a hardcoded list ([ADR-0061](adr/0061-sport-catalog.md)).

The deployment shape is chosen on the same principle, and it is the constraint with the least off-the-shelf support: **three continents, exactly one machine per continent** ([ADR-0086](adr/0086-capacity-planning-baseline.md), [ADR-0031](adr/0031-active-active-application-deployment.md)).

A three-continent platform with a rack of machines per region is a solved problem — every vendor's high-availability guidance is written for it, and the answer is intra-region redundancy with asynchronous replication between regions. That shape lets a designer skip the question this deployment has to answer, because **there is no local peer to fail over to**. High availability must come from a quorum stretched across 80-200 ms links or it does not exist at all, and that single fact propagates into every stateful component:

- **Five quorums share one failure domain and one set of links** — Postgres under `synchronous_commit = on` with `ANY 2` ([ADR-0088](adr/0088-synchronous-replication-postgres.md)), etcd, Vault Raft, ElasticSearch, and RabbitMQ ([ADR-0079](adr/0079-rabbitmq-topology.md)). They must agree on what a majority is and behave identically when they cannot reach one, rather than each taking its own library default.
- **Partition policy becomes a platform decision, not five component decisions.** One rule everywhere: the minority side stops, the majority side continues. `ANY 2` for Postgres, `pause_minority` for RabbitMQ, Raft majority for the rest.
- **Cross-continent acknowledgement latency has to be engineered off the user path**, since it cannot be engineered away. This is why event publishing goes through a transactional outbox with a background relay rather than being emitted from a request handler — the relay absorbs the majority-ack wait that a user would otherwise sit through.
- **Where a leader sits stops being an implementation detail.** A quorum-queue leader or a Postgres primary on the wrong continent turns a region-local operation into two intercontinental round-trips, so placement is specified rather than left to defaults.

The topology is falsifiable, and the condition is named: if WAN partitions become routine rather than exceptional, the premise has failed. The response is not to tune detection thresholds until the alarms stop — it is a second machine per region, at which point conventional intra-region clustering with inter-region federation becomes the correct design and the guidance written for that shape starts applying.

## Service decomposition

The domain spans **nine cooperating services** per [ADR-0071](adr/0071-service-decomposition-nine-services.md), the ninth added by [ADR-0107](adr/0107-marketing-service-bounded-context.md). Each owns a slice of the model and a slice of the database (per [ADR-0072](adr/0072-database-per-service.md)). The decomposition is not arbitrary — each service represents a distinct bounded context with materially different operational characteristics:

| Service | Bounded context | Owns |
|---|---|---|
| `sportlegion_booking` | Transactional core | Tenant, User, Location, Sport, Service, Trainer, Booking, ClassInstance, Resource, ResourceBooking, Membership (subscription), MembershipPlan, AuditLog, Exercise, ProgramTemplate, UserProgram, ScheduledSession, WearableAccount/Activity/Readiness |
| `sportlegion_bot` | Multi-messenger conversation | (no Postgres) — Redis FSM only |
| `sportlegion_ai` | RAG assistant | (no Postgres) — Qdrant + S3 |
| `sportlegion_payments` | Payment provider integration | PaymentIntent, ProviderWebhook, Reconciliation |
| `sportlegion_notifications` | Fan-out delivery | Template, Delivery, Bounce, OptOut |
| `sportlegion_search` | Catalog search | SearchIndex (denormalised projections), SearchLog, FacetCache |
| `sportlegion_warehouse` | Analytics platform | (ClickHouse + warehouse_metadata_db for Airflow / dbt) |
| `sportlegion_realtime` | Live updates | (Redis pub/sub; optional connection registry) |
| `sportlegion_marketing` | Growth engineering | Campaign, Audience (definition + materialised cohort), Experiment, VariantAssignment, AutomationRule, AttributionPath, MarketingTemplate |

This DESIGN document focuses on the **booking domain** as the canonical source of truth for users, catalog, sessions, and lifecycle states. The other services consume this domain via HTTP APIs and RabbitMQ events; their internal models are documented in their own service-level docs.

## Core domain model

The system is structured into five overlapping subdomains:

1. **Tenancy** — tenants and tenant-scoped resources.
2. **Catalog & identity** — sports, services, trainers, locations, users.
3. **Booking & capacity** — sessions, class instances, waitlists, resources.
4. **Pricing & memberships** — drop-in payments, recurring subscriptions.
5. **Workout & wearables** — programmes, exercises, sets, biometric data ingestion.

### Tenancy

```mermaid
erDiagram
    Tenant ||--o{ TenantDomain : "owns"
    Tenant ||--o{ Location : "operates"
    Tenant ||--o{ User : "registers"
    Tenant ||--o{ Service : "configures"
    Tenant ||--o{ Trainer : "employs"
    Tenant ||--o{ Booking : "scopes"
    Tenant ||--o{ MembershipPlan : "offers"
    Tenant ||--o{ AuditLog : "scopes"
```

Tenant is the top-level isolation boundary. Every business entity in the booking domain carries `tenant_id`. Cross-tenant queries are forbidden by default — RLS enforces this even if application code forgets the filter (per [ADR-0075](adr/0075-row-level-security.md)).

### Catalog & identity

```mermaid
erDiagram
    Tenant ||--o{ User : "registers"
    Tenant ||--o{ Location : "operates"
    User ||--o{ RoleMembership : "has roles"
    User ||--o{ ExternalIdentity : "links via OAuth/messenger"
    User ||--o{ UserSportSkill : "declares skill levels"
    User ||--o{ Booking : "books"
    User ||--o{ ResourceBooking : "reserves"
    Location ||--o{ Trainer : "employs"
    Location ||--o{ FacilitySessionPrice : "prices"
    Location ||--o{ RoleMembership : "scopes"
    Location ||--o{ Resource : "houses"
    Sport ||--o{ Service : "categorises"
    Sport ||--o{ Exercise : "categorises"
    Sport ||--o{ Resource : "compatible with"
    Service ||--o{ FacilitySessionPrice : "priced at"
    Service ||--o{ TrainerService : "performed as"
    Trainer ||--o{ TrainerService : "performs"
    Trainer ||--o{ TimeOff : "is off during"
```

`Sport` is **not** tenant-scoped — it is a global controlled vocabulary shared across all tenants per [ADR-0061](adr/0061-sport-catalog.md). All other entities in this subdomain are tenant-scoped.

### Booking & capacity

```mermaid
erDiagram
    Tenant ||--o{ Booking : "scopes"
    Tenant ||--o{ ClassInstance : "scopes"
    User ||--o{ Booking : "books"
    User ||--o{ WaitlistEntry : "queues for"
    User ||--o{ ResourceBooking : "reserves"
    Service ||--o{ ClassInstance : "scheduled as"
    Trainer ||--o{ ClassInstance : "leads"
    Location ||--o{ ClassInstance : "hosts"
    Trainer ||--o{ Booking : "fulfills"
    ClassInstance ||--o{ Booking : "confirms"
    ClassInstance ||--o{ WaitlistEntry : "queues"
    Booking ||--o{ Payment : "paid by"
    Resource ||--o{ ResourceBooking : "reserved as"
    Resource ||--o{ ResourceSlot : "shared via"
    ResourceSlot ||--o{ ResourceBooking : "fills"
```

`Payment` is the boundary between booking and `sportlegion_payments` — the payment record in the booking database is a *reference* (`payment_intent_id`, `provider`, `state`, `amount`, `currency`, copy-of-status), with the canonical lifecycle state owned by `sportlegion_payments` and synchronised via events.

### Pricing & memberships

```mermaid
erDiagram
    Tenant ||--o{ MembershipPlan : "offers"
    Tenant ||--o{ Membership : "scopes"
    User ||--o{ Membership : "subscribes to"
    Membership }o--|| MembershipPlan : "follows"
    Location ||--o{ MembershipPlan : "scoped to"
    MembershipPlan ||--o{ Membership : "instantiated by"
    Booking }o--o| Membership : "covered by"
    Booking }o--o| Payment : "paid drop-in"
    ResourceBooking }o--o| Membership : "covered by"
    ResourceBooking }o--o| Payment : "paid drop-in"
```

`MembershipPlan.location_scope` distinguishes single-location from network-wide plans. A network-wide plan is restricted to **one tenant's** network — no cross-tenant plan exists by design.

### Workout programming & wearables

```mermaid
erDiagram
    Tenant ||--o{ UserProgram : "scopes"
    Tenant ||--o{ ProgramTemplate : "owns"
    User ||--o{ UserProgram : "follows"
    UserProgram }o--|| ProgramTemplate : "instantiates"
    ProgramTemplate ||--o{ ProgramTemplateBlock : "scheduled as"
    ProgramTemplateBlock ||--o{ ProgramTemplateExercise : "prescribes"
    UserProgram ||--o{ ScheduledSession : "produces"
    ScheduledSession }o--o| Booking : "fulfilled by"
    ScheduledSession ||--o{ SessionExercise : "logs"
    SessionExercise ||--o{ SessionSet : "tracks"
    SessionExercise }o--|| Exercise : "instance of"
    User ||--o{ WearableAccount : "links"
    WearableAccount ||--o{ WearableActivity : "imports"
    WearableAccount ||--o{ WearableReadiness : "imports"
    WearableActivity }o--o| ScheduledSession : "matched to"
```

`Exercise` is **not** tenant-scoped — like `Sport`, it is a global library per [ADR-0065](adr/0065-workout-programming-model.md). `ProgramTemplate` is tenant-scoped (operators have their own programmes), but the `Exercise` building blocks are shared.

### Key entities

**Tenant** — the SaaS-customer organisation. `tenant(id, name, slug, status, billing_email, plan_code, created_at, suspended_at, deleted_at)`. `status ∈ {active, trial, suspended, cancelled}` controls platform-level access; suspended tenants' users cannot log in. Owned by `sportlegion_booking` as the source of truth; tenant-lifecycle events flow through `tenant.events` to all services per [ADR-0073](adr/0073-multi-tenancy-organization.md).

**TenantDomain** — `tenant_domain(tenant_id, hostname, verified_at, deleted_at)` for tenants that want their own custom domain (`booking.dynamoclub.ru` → tenant `dynamo`). Hostname verification via DNS TXT record.

**User** — a single identity within a tenant across all channels (Telegram, web, native messenger adapters). Carries `tenant_id` (FK to tenant), and supports Telegram login (`telegram_user_id`), email/password (`email` + `password_hash` via argon2id), and OAuth providers (Google, Apple, Yandex, Telegram Login per [ADR-0058](adr/0058-oauth-identity-providers.md)) plus phone-OTP (per [ADR-0095](adr/0095-trai-dlt-sms-msg91.md), distinct from OAuth). Uniqueness: `UNIQUE (tenant_id, lower(email)) WHERE deleted_at IS NULL` — same email allowed in different tenants and after soft-delete. Carries `preferred_locale`, `preferred_currency`, `country_code`, `home_region` (`eu` | `us` | `ap`), `consent_flags`, soft-delete columns.

**ExternalIdentity** — `(user_id, provider_kind ∈ {oauth, messenger}, provider, external_user_id)` with provider-specific tokens (encrypted at rest via Vault Transit per [ADR-0077](adr/0077-secrets-management-vault.md)). Co-locates OAuth identity links and messenger-platform user links under one schema ([ADR-0058](adr/0058-oauth-identity-providers.md), [ADR-0057](adr/0057-multi-messenger-ingress.md)). Soft-deletable.

**Location** — a gym belonging to a tenant. Carries `tenant_id`, `country_code` (ISO 3166), `default_locale` (BCP 47), `currency` (ISO 4217), `timezone`, `payment_provider` (enum over MOCK, STRIPE, RAZORPAY, CASHFREE), and weekly `working_hours` as JSONB. Soft-deletable.

**Sport** — controlled vocabulary of **120 seeded disciplines** covering the union of the Paris 2024 and LA28 Summer Olympic programmes (55 disciplines — the union, because a facility that runs cricket does not care which Games it was in), all Winter Olympic disciplines (Milano Cortina 2026, 16 sports), region-popular non-Olympic sports (Pétanque, Faustball, Bocce, American Football, Kabaddi, Pickleball, etc.), and cross-cutting fitness modalities (CrossFit, HIIT, Yoga variants, Pilates, Spinning, etc.). **Not tenant-scoped** — global vocabulary. Carries `family` (closed enum: team_ball, racket, combat, aquatic, mind_body, etc.), `physical_intensity` (1-5), and `medical_attention_tier` (1-3) — the last drives Safety Reviewer routing for AI assistant ([ADR-0061](adr/0061-sport-catalog.md)).

**Service** — a catalog entry, scoped to a tenant. References a `sport_id` (global) and a `format_code` (closed enum: `group` / `mini_group` / `personal` / `pair` / `self_led` per [ADR-0062](adr/0062-session-formats.md)). Carries `tenant_id`, `duration_minutes` (default 60), `capacity_min/default/max`, `skill_level`, internationalised `title_i18n` / `description_i18n` / `recovery_notes_i18n`. **Does not hold price** — pricing is per-location. Soft-deletable.

**FacilitySessionPrice** — junction between Location and Service, holding `base_price` in the location's currency. Carries `tenant_id` for RLS scope. The *absence* of a row means the service is not offered at that location.

**Trainer** — a practitioner at a tenant's specific Location. Carries `tenant_id`, own `working_hours` JSONB, declared sport specialisations. Soft-deletable.

**TrainerService** — junction between Trainer and Service with optional `price_override` and `duration_override`. Tenant-scoped via the parent FKs.

**Booking** — an appointment for class- or 1:1-format sessions. Tracks `tenant_id`, `user_id`, `trainer_id`, `service_id`, `location_id`, `class_instance_id` (NULL for 1:1, required for group/mini-group), `start_at` and `end_at` as `timestamptz`, `status` (DRAFT → HOLD → CONFIRMED → CANCELLED | EXPIRED | COMPLETED | NO_SHOW), `visit_mode` (`drop_in` | `membership_month` | `membership_year`), `membership_id` or `payment_intent_ref` (mutually exclusive — one funds the booking), `price_total`, `currency`, `expires_at` for the HOLD's 15-minute countdown. Booking is **not soft-deletable** — status state machine is the source of truth (CANCELLED, EXPIRED handle "deleted" semantics).

**ClassInstance** — a scheduled run of a group/mini-group `Service` ([ADR-0066](adr/0066-class-capacity-waitlist-skill-levels.md)). Carries `tenant_id`, one row per (trainer, start_at). `capacity_max`, `confirmed_count` (atomic counter), `waitlist_count`, `skill_level`, `cancel_threshold_min_attendees`.

**WaitlistEntry** — `(class_instance_id, user_id, position, status, promotion_offered_at, promotion_expires_at)`. 30-minute TTL on promotions ([ADR-0066](adr/0066-class-capacity-waitlist-skill-levels.md)). Tenant-scoped.

**UserSportSkill** — `(user_id, sport_id, skill_level, self_reported, verified_by_trainer_user_id)` declaring a user's level per sport. Tier-3 sports require trainer verification for `advanced` / `elite`. Tenant-scoped via `user_id`.

**Resource** — a physical asset bookable independently of trainers (court, lane, rack, machine, room, field, ring, mat-area, cage, simulator). Carries `tenant_id`, `resource_kind`, `sport_id` and `sport_compatibility[]`, `capacity_max`, `quantity`, `setup_minutes` and `teardown_minutes` buffers ([ADR-0067](adr/0067-equipment-and-resource-booking.md)). Soft-deletable.

**ResourceBooking** — separate from `Booking`. Same lifecycle states, enforced via an EXCLUDE constraint with buffered range. Shared-capacity resources use `ResourceSlot` rows with atomic counters analogous to `ClassInstance`. Tenant-scoped. Not soft-deletable (status state machine).

**Payment (reference)** — in the booking database, this is a *reference* row pointing to the canonical `PaymentIntent` in `sportlegion_payments_db`. Carries `tenant_id`, `payment_intent_id`, `provider`, `status_local` (kept in sync via `payment.events`), `amount_minor`, `currency`, `created_at`. The single source of truth for the actual transaction state lives in `sportlegion_payments` per [ADR-0071](adr/0071-service-decomposition-nine-services.md).

**MembershipPlan** — a catalogued recurring product. Tenant-scoped. Carries `tenant_id`, `code`, `visit_mode` (`membership_month` | `membership_year`), `location_scope` (`single_location` | `all_locations` — within tenant), `price` and `currency`, `billing_period`, `included_session_formats[]`, `included_sport_families[]`, `excluded_service_codes[]`, `visit_allowance` (`unlimited` | `capped` with `visits_per_period`), `minimum_term_months`, `cancellation_notice_days`, `subscription_provider_ref` ([ADR-0063](adr/0063-visit-and-membership-pricing.md), [ADR-0068](adr/0068-subscription-billing.md)). Soft-deletable.

**Membership** — a user's subscription instance. Tracks `tenant_id`, `status` (active / cancelled / past_due / paused / expired), `current_period_start/end`, `cancel_requested_at` and `cancel_effective_at`, `paused_at` and `paused_until`, `visits_used_this_period`, `subscription_id_external`. The actual subscription provider lifecycle lives in `sportlegion_payments`.

**RoleMembership** — `(user_id, location_id, role)` triple granting a role (`CLIENT`, `TRAINER`, `ADMIN`, `SUPER_ADMIN`, `TENANT_ADMIN`) at a location, or globally within tenant when `location_id` is null. Carries `tenant_id`. **Distinct from `Membership`** (subscription) — same name in casual speech, different concern.

A new role `PLATFORM_ADMIN` exists *only* on the platform side (SportLegion staff) and is not represented in `RoleMembership` — it lives in a separate `platform_admin` table outside the tenant scope, since it crosses tenants.

**TimeOff** — `(trainer_id, start_at, end_at)` removing a trainer's availability. Tenant-scoped via parent. Soft-deletable.

**Exercise** — controlled vocabulary library of training movements. **Not tenant-scoped** — global library per [ADR-0065](adr/0065-workout-programming-model.md). Carries `family`, `metric_kind`, `primary_muscle`, `secondary_muscles[]`, `equipment_required[]`, `medical_attention_tier`.

**ProgramTemplate** — coach-curated reusable plan ("12-Week Beginner Powerlifting"). Tenant-scoped — operators own their programmes. `duration_weeks`, `sessions_per_week`, `skill_level`, `goal`, `visibility` (`private` | `location` | `tenant_network`). Composed of `ProgramTemplateBlock` and `ProgramTemplateExercise`. Soft-deletable.

**UserProgram** — a user's running instance of a `ProgramTemplate`. Tenant-scoped. Carries dates, status, pause count.

**ScheduledSession** — concrete planned session within a `UserProgram`. Optionally linked to a `Booking`. Tracks `completed_at`, `perceived_effort`, `perceived_quality`, `skipped_reason`. Tenant-scoped.

**SessionExercise** + **SessionSet** — actual execution log. `SessionSet` carries reps, weight_kg, duration_seconds, distance_metres, RPE, RIR, tempo_actual, rest_seconds, bar_speed_mps. Tenant-scoped via parent.

**WearableAccount** — `(user_id, provider, external_user_id, scopes_granted[], encrypted tokens, consent_version)` linking a Strava / Garmin / WHOOP / Polar account. Tokens are column-encrypted via Vault Transit per [ADR-0077](adr/0077-secrets-management-vault.md). Tenant-scoped via `user_id`.

**WearableActivity** + **WearableReadiness** — normalised time-series imported from wearables. Tenant-scoped via `user_id`.

**AuditLog** — one row per administrative action. Tenant-scoped. Append-only — never deleted (retention managed by archival policy). Paired with a separate **Interaction log** owned by the bot. See [ADR-0011](adr/0011-interaction-log-vs-audit-log.md).

### External identifiers and catalog imports

Every catalog entity (`Location`, `Service`, `Trainer`, `Sport`, `Exercise`, `FacilitySessionPrice`, `TrainerService`) carries optional `external_source` and `external_id` columns with a uniqueness constraint on `(tenant_id, external_source, external_id)`. They let an import pipeline reconcile a tenant's catalogue with whatever system a new operator is migrating from — Mindbody, ClubReady, Glofox, a legacy CSV. Entities created inside SportLegion leave both columns null. See [ADR-0010](adr/0010-external-id-catalog-import.md).

### Soft-delete pattern

Soft-delete-eligible entities (User, Service, Trainer, Location, ExternalIdentity, MembershipPlan, ProgramTemplate, Resource, TimeOff, etc. per [ADR-0074](adr/0074-soft-delete-pattern.md)) carry:

- `deleted_at TIMESTAMPTZ NULL` — null when alive
- `deleted_reason TEXT NULL` — short code (`'user_initiated'`, `'admin_action'`, `'merge_duplicate'`)
- `deleted_by UUID NULL` — actor who performed the soft-delete

ORM models declare a base query class that includes `WHERE deleted_at IS NULL` by default. Unique constraints use partial indexes: `UNIQUE (tenant_id, lower(email)) WHERE deleted_at IS NULL`.

Soft-delete is distinct from GDPR-erasure. GDPR-erasure runs at 30 days post-soft-delete and replaces PII columns with anonymised placeholders, preserving referential integrity but eliminating personal data. See [ADR-0074](adr/0074-soft-delete-pattern.md).

Booking, ResourceBooking, AuditLog, Payment(ref), and append-only logs are **not** soft-deletable — their lifecycle state machine handles the equivalent semantics.

### Primary key strategy

Entity tables use **UUID v7** primary keys: time-sortable, B-tree-friendly, and externally indistinguishable from UUID v4. Junction tables (`TrainerService`, `RoleMembership`, `FacilitySessionPrice`, `UserSportSkill`) use **composite primary keys** over their natural foreign-key combinations including `tenant_id`. See [ADR-0020](adr/0020-uuid-v7-primary-keys.md).

## Critical invariants

These are enforced at the database layer so that application bugs cannot violate them.

### Tenant isolation (RLS)

Every business table has Row-Level Security enabled with the policy `tenant_id = current_setting('app.current_tenant')::uuid`. The application sets `SET LOCAL app.current_tenant = '<uuid>'` at the start of every transaction, sourced from the request's authenticated tenant. Cross-tenant data exposure is technically impossible for application users (`*_app`) — even raw SQL queries that omit the filter are silently filtered by Postgres. See [ADR-0075](adr/0075-row-level-security.md).

`SET LOCAL` discipline is critical: in PgBouncer transaction-pooling mode (per [ADR-0072](adr/0072-database-per-service.md)), forgetting `LOCAL` would leak the variable across tenant boundaries on a pooled connection — a critical cross-tenant data-leak vulnerability. Enforced by lint rule, integration test, and code review.

### Non-overlapping confirmed bookings (1:1)

A PostgreSQL `EXCLUDE` constraint using a GiST index on `(tenant_id, trainer_id, tstzrange(start_at, end_at, '[)'))` guarantees that two confirmed 1:1 bookings for the same trainer cannot overlap. `tenant_id` is part of the constraint but only as a redundant safety — RLS already isolates tenants. Holds contribute to the constraint only while they remain unexpired. Application code observes an `IntegrityError` on conflict and returns a `409 Conflict` response with an RFC 7807 problem document. See [ADR-0004](adr/0004-booking-conflict-detection.md).

### Atomic class capacity (group / mini-group)

Group bookings cannot use the EXCLUDE constraint. Capacity enforcement uses an atomic counter via WHERE-clause UPDATE on `class_instance.confirmed_count`:

```sql
UPDATE class_instance
SET confirmed_count = confirmed_count + 1
WHERE id = $1 AND confirmed_count < capacity_max AND status = 'scheduled'
RETURNING id;
```

Zero rows returned ⇒ class is full ⇒ application offers waitlist. One row returned ⇒ race-safe, proceed with booking insert in the same transaction. RLS automatically scopes the UPDATE to the current tenant. See [ADR-0066](adr/0066-class-capacity-waitlist-skill-levels.md).

### Atomic resource booking with setup/teardown buffer

Resource bookings are non-overlapping per `(tenant_id, resource_id, resource_instance_idx)`, with the range buffered by `setup_minutes` and `teardown_minutes`. Same EXCLUDE-constraint discipline as 1:1 bookings, applied to a generated `buffered_range` column. See [ADR-0067](adr/0067-equipment-and-resource-booking.md).

### Atomic membership visit counter

Bookings paid via membership require the same race-safe pattern: `UPDATE membership SET visits_used_this_period = visits_used_this_period + 1 WHERE id = $1 AND visits_used_this_period < visits_per_period RETURNING *`. Zero rows ⇒ visit allowance exhausted, fall through to drop-in. RLS scopes to current tenant. See [ADR-0063](adr/0063-visit-and-membership-pricing.md).

### Idempotent payments

All endpoints with payment side effects accept an `Idempotency-Key` header. The server hashes it with SHA-256 and upserts into a unique column on `Payment` (booking-side ref) and `PaymentIntent` (payments-side canonical). A retry with the same key observes the original outcome rather than creating a duplicate charge. See [ADR-0005](adr/0005-idempotency-via-sha256-keys.md).

### Currency consistency

A booking's `currency` always equals its `location.currency`. A `FacilitySessionPrice`'s `currency` equals its `location.currency`. A `MembershipPlan`'s `currency` equals its `location.currency` (or any of its locations' currency for `all_locations` plans, but never crosses tenants). These are check-constrained at the database layer. The system never performs FX conversion inside transactional paths; conversion is a reporting concern, isolated in the warehouse.

### Skill-level gating for Tier-3 sports

`UserSportSkill` for a Tier-3 sport (combat, Olympic weightlifting, equestrian, plyometrics-heavy programs per [ADR-0061](adr/0061-sport-catalog.md)) requires `verified_by_trainer_user_id` for `advanced` / `elite` levels. Self-reported `advanced` for these sports is downgraded to `intermediate` until trainer verification. Bookings against such classes block at booking time with a `requires_trainer_verification` outcome.

### `home_region` as deployment invariant

`User.home_region` is an enum of `eu` | `us` | `ap`, set at registration from `country_code`. It is not used for routing in the MVP — the entire system runs on one Postgres cluster — but it will be the key the API gateway reads from the JWT to route a user's requests to a region-local instance in Phase B of the deployment plan (see *Evolution* below). Carrying the invariant in the MVP makes that later migration a middleware change instead of a schema migration.

## Data flow: booking a 1:1 personal training session (multi-service)

The full flow now spans booking, payments, notifications, and (asynchronously) warehouse. The customer-visible synchronous path is preserved; side-effects fan out via RabbitMQ events.

```mermaid
sequenceDiagram
    actor Client
    participant Bot as sportlegion_bot
    participant API as sportlegion_booking
    participant Pay as sportlegion_payments
    participant Provider as Stripe/Razorpay/Cashfree
    participant MQ as RabbitMQ
    participant Not as sportlegion_notifications
    participant WH as sportlegion_warehouse
    participant DB as PostgreSQL

    Client->>Bot: "Book Mitte, personal training, 18:00 tomorrow"
    Bot->>API: POST /v1/bookings/draft (user JWT)
    API->>DB: INSERT Booking (tenant_id, status=DRAFT)
    API-->>Bot: 201, booking_id

    Bot->>API: POST /v1/bookings/{id}/hold<br/>Idempotency-Key: <uuid>
    API->>DB: UPDATE status=HOLD, expires_at=now()+15m
    API->>Pay: POST /v1/payment-intents (service JWT, scope=booking:payments:write)
    Pay->>DB: INSERT PaymentIntent (tenant_id, status=PENDING)
    Pay->>Provider: create payment intent
    Provider-->>Pay: client_secret
    Pay-->>API: payment_intent_id, client_secret
    API-->>Bot: 200, payment_intent_id, deposit_amount, client_secret

    Bot->>Provider: redirect user to checkout
    Provider-->>Pay: webhook: payment succeeded
    Pay->>DB: UPDATE PaymentIntent status=SUCCEEDED
    Pay->>MQ: publish payment.received

    MQ-->>API: payment.received
    API->>DB: UPDATE Booking status=CONFIRMED
    API->>MQ: publish booking.confirmed

    MQ-->>Not: booking.confirmed
    Not->>Bot: HTTP push of notification preferences
    Not-->>Client: notification (Telegram message via bot)

    MQ-->>WH: booking.confirmed (CDC + event)
    WH->>WH: append fact_booking_lifecycle
```

## Data flow: registering for a group class with capacity

```mermaid
sequenceDiagram
    actor Client
    participant Bot as sportlegion_bot
    participant API as sportlegion_booking
    participant DB as PostgreSQL
    participant MQ as RabbitMQ
    participant RT as sportlegion_realtime

    Client->>Bot: "Sign me up for tomorrow 19:00 yoga at Mitte"
    Bot->>API: POST /v1/class-instances/{id}/register

    Note over API,DB: Atomic capacity claim (RLS-scoped)
    API->>DB: UPDATE class_instance SET confirmed_count = confirmed_count + 1<br/>WHERE id=? AND confirmed_count < capacity_max RETURNING id

    alt class full
        DB-->>API: 0 rows
        API-->>Bot: 409 + "join_waitlist?" suggestion
        Bot-->>Client: "Class is full. Join the waitlist?"
        Client->>Bot: yes
        Bot->>API: POST /v1/class-instances/{id}/waitlist
        API->>DB: INSERT waitlist_entry (position = MAX(position)+1)
        API-->>Bot: 200, position=3
    else capacity ok
        DB-->>API: 1 row
        Note over API,DB: Membership coverage check
        API->>DB: UPDATE membership SET visits_used_this_period += 1<br/>WHERE id=? AND visits_used_this_period < visits_per_period RETURNING *
        alt membership covers
            API->>DB: INSERT Booking (visit_mode=membership_month, membership_id)
            API-->>Bot: 200, "Confirmed via membership"
        else no membership / visits exhausted
            API-->>Bot: 200, "Drop-in payment required"
            Note over Bot,API: Falls through to payment flow above
        end
    end

    API->>MQ: publish class.registered
    MQ-->>RT: class.registered
    RT-->>Bot: WebSocket push: live class roster updated
```

## Scaling and resilience

### Availability query

Looking up free slots for a trainer or a class is the hottest read path. The strategy is:

1. Cache slot calculations per `(tenant_id, trainer_id, YYYY-MM-DD)` in Redis with a 60-second TTL.
2. On every booking state transition, invalidate exactly the affected cache keys — not the whole availability space.
3. The calculation runs over the trainer's `working_hours`, their active `TimeOff` windows, existing `Booking` rows, and `ClassInstance` rows intersecting the day, all RLS-scoped to the current tenant.

Resource availability is computed similarly per `(tenant_id, resource_id, YYYY-MM-DD)`.

The p99 target for `/v1/availability/slots` is under 200 ms at 100 RPS. No baseline has been measured — there is no runtime code to measure — so this is a target the first implementation phase has to hit, not a number anything has produced.

### Per-service connection pool isolation

With database-per-service per [ADR-0072](adr/0072-database-per-service.md), each service has its own PgBouncer pool, sized for its workload. A spike in payment-webhook traffic cannot starve the booking pool — they connect to different databases through different pools. Noisy-neighbour problems at the cluster level are eliminated.

### Timing constants

Several user-visible behaviours are governed by timing and TTL constants that must stay consistent with each other. The canonical table of values is collected in [ADR-0008](adr/0008-timing-and-ttl-constants.md).

At a glance: HOLD expires in 15 minutes; the expire-holds Celery job sweeps every 60 seconds; availability cache TTL is 60 seconds; JWT access tokens live 15 minutes; service-identity JWT tokens live 15 minutes; refresh tokens 30 days; waitlist promotion TTL 30 minutes.

### Fail-open policy for auxiliary systems

External dependencies are classified as **primary** (Postgres writes, JWT signing, payment / subscription provider — fail closed) or **auxiliary** (Redis cache, rate-limit counters, interaction-log writes, OpenAI / Qdrant calls, wearables APIs, search-index updates, notification delivery — fail open with explicit degraded fallback). An auxiliary outage never becomes a primary outage. Every fallback path emits a structured log event and a Prometheus counter so degradation is observable. See [ADR-0006](adr/0006-fail-open-for-auxiliary-systems.md).

### Connection pooling

SQLAlchemy is configured with explicit `pool_size`, `max_overflow`, and `pool_pre_ping=True`. Redis uses `redis.ConnectionPool`. RabbitMQ connections are persistent per-service with multiplexed channels. Database utilisation is kept below 80% pool under load; alerts fire earlier.

### External service failure modes

Every call to OpenAI, Qdrant, payment providers, wearables APIs, or notification SDKs runs under a circuit breaker (`pybreaker`) with an explicit timeout (`httpx` timeout parameters, not global defaults). The circuit opens after consecutive failures and falls back to a canned response or queue retry rather than blocking caller threads.

## Internationalisation

Nine Tier-1 locales, defined in [ADR-0116](adr/0116-i18n-architecture.md), which is the source of truth for the set and for the evidence behind each entry:

- `en-US` — English, United States (engineering default; product fallback for every gap)
- `en-GB` — English, United Kingdom (EU operator-tenants prefer British spelling)
- `fr-FR` — French (Paris)
- `de-DE` — German (Berlin)
- `it-IT` — Italian (Rome)
- `es-ES` — Spanish (Madrid / Barcelona expansion)
- `hi-IN` — Hindi (Mumbai)
- `en-IN` — English, India (business default in urban India)
- `ru-RU` — Russian (diaspora — ~2.5M Russian speakers in Germany (Destatis Mikrozensus 2023), Berlin's own community estimated at 150-250k, plus Paris, Rome and Los Angeles)

Catalog entities (`Service`, `Sport`, `Exercise`, `MembershipPlan`) store i18n text in JSONB columns with locale keys. The fallback chain resolves to `en-US` when a key is missing. The web frontend, Telegram bot, and notifications service format dates, times, and currencies via `babel` with the user's `preferred_locale`. See [ADR-0013](adr/0013-i18n-via-jsonb.md).

Tenant-specific locales: future tenants may add or remove locales — the schema does not assume a fixed set. Tenant config carries `enabled_locales[]`.

## Privacy by design

SportLegion treats the six universal principles of PII protection — the common denominator of GDPR, CCPA, and every other modern privacy regime — as baseline engineering practice, independent of any specific jurisdiction.

1. **Consent** — explicit, not implied. Account creation requires a distinct checkbox for terms and privacy policy; a separate checkbox captures marketing consent; sensitive categories (wearables data ingestion, biometric image analysis) require their own opt-in with a one-time disclosure. Consent timestamp and version recorded per category on `User.consent_flags`.

2. **Purpose limitation** — collect only what a concrete product flow requires. The schema contains no catch-all JSON blob for PII, no "just in case" columns. Each persisted field has a documented purpose.

3. **Data subject rights** — the backend exposes a full set of self-service endpoints: `GET /v1/me` (access), `PATCH /v1/me` (rectification), `DELETE /v1/me` (erasure: soft-delete then 30-day GDPR-anonymisation per [ADR-0074](adr/0074-soft-delete-pattern.md)), `GET /v1/me/export` (portability), `GET /v1/me/wearables` and `DELETE /v1/me/wearables/{provider}` (wearable connection management with provider-side revocation per [ADR-0064](adr/0064-wearables-integration.md)).

4. **Data minimisation and retention** — bookings and audit logs have bounded retention windows. Wearable activity rows retained 24 months; raw `provider_data` JSONB pruned at 12 months. Soft-deleted users are hard-anonymised by an Airflow DAG at 30 days post-soft-delete.

5. **Security** — passwords are argon2id; TLS is mandatory end-to-end (Cloudflare → nginx-sidecar → Uvicorn); object storage uses server-side encryption; structured logging filters out `password`, `email`, `phone`, token, wearable-token, and provider-customer-id fields per [ADR-0012](adr/0012-log-payload-sanitisation.md). Sensitive columns (wearable tokens, refresh tokens) are encrypted via Vault Transit per [ADR-0077](adr/0077-secrets-management-vault.md). Inter-service mTLS per [ADR-0080](adr/0080-service-to-service-auth.md).

6. **Accountability** — every administrative action lands in the `AuditLog`. New features touching PII or biometric data are accompanied by a lightweight DPIA in an ADR.

This is *privacy-by-design scaffolding*, not a certified compliance programme. The commitment is that the surfaces are in place — a commercial deployment would turn them on without an architectural rewrite. See [ADR-0021](adr/0021-compliance-posture.md).

## Continuous AI ingestion

The AI service answers questions from a corpus of sport documentation. The corpus is not frozen at deploy time — administrators upload new documents without a redeploy.

### Pipeline

```text
Admin              POST /v1/admin/ai/documents (user JWT, scope=ai:corpus:write)
   │               multipart: file + metadata
   ▼
sportlegion_booking
   │  streams file into MinIO (S3-compatible, per-tenant prefix)
   │  inserts `ai_documents` row (tenant_id, status=PENDING, version=N)
   │  publishes `corpus.document.uploaded` on RabbitMQ
   ▼
RabbitMQ (corpus.events → q.ai_ingestion)
   ▼
sportlegion_ai worker
   1. downloads the file from MinIO
   2. parses by detected MIME type (PDF, DOCX, Markdown, HTML)
   3. chunks via LangChain's recursive splitter with semantic boundaries
   4. enriches each chunk with metadata (tenant_id, doc_id, version, sport_id, locale, location_id)
   5. embeds via OpenAI text-embedding-3-large (MRL-truncatable per ADR-0051)
   6. upserts into Qdrant tenant-scoped collection (per-tenant collection name) with multi-vector
   7. on version > 1 atomically deletes the old version's chunks
   8. updates the row (status=INDEXED, chunk_count, indexed_at)
   9. publishes `corpus.document.indexed`
   ▼
Admin polls or subscribes via realtime SSE for live status updates.
```

### Versioning and idempotency

Every upload of a logical document (matched by `(tenant_id, slug)`) creates a new version. The previous file stays in MinIO as an archived copy; its vector chunks are removed atomically. Every event carries a UUID `event_id` per [ADR-0078](adr/0078-inter-service-event-taxonomy.md); the consumer maintains a `processed_events` table and skips duplicates.

### Security posture

- The parser is chosen by detected MIME, not by file extension.
- Each chunk passes OpenAI Moderation before embedding; flagged documents are rejected.
- Retrieval filters by `(tenant_id, is_published)` — a new version is invisible until administrator-published, and queries only return chunks within the user's tenant.
- Uploads are authenticated; events carry the acting administrator's identity, the filename, and a checksum.

## AI safety and security

The RAG service is the most externally exposed surface from an adversarial standpoint. In a sport domain, AI errors translate directly into real-world consequences — a wrong answer about contraindications can lead to a real injury — so security is treated as a first-class design concern. Tier-3 sports per [ADR-0061](adr/0061-sport-catalog.md) carry the highest care; their contraindication queries route through the Safety Reviewer ([ADR-0028](adr/0028-multi-agent-role-decomposition.md)), the Debate Graph ([ADR-0054](adr/0054-multi-agent-debate.md)), and HITL interrupt ([ADR-0069](adr/0069-human-in-the-loop-interrupt-pattern.md)) by default.

The threat model follows the **OWASP LLM Top 10**, consolidated in [ADR-0029](adr/0029-ai-security-posture.md). Highlights:

- **Prompt injection** — `ChatPromptTemplate` with structured parameters, never string concatenation. `intent_router` classifies inputs; off-topic and abuse short-circuit to canned responses. RAG documents come from a closed per-tenant corpus.
- **Insecure output handling** — Structured output via Pydantic schemas. Outputs escaped with `html.escape` and sanitised via `bleach`.
- **Denial of service / wallet** — Per-user rate limits via `slowapi`; input tokens capped via `tiktoken`; output tokens capped; Redis response cache; `pybreaker` circuit; daily budget alarms in Prometheus.
- **Sensitive information disclosure** — `safety_filter` node appends mandatory disclaimers for `contraindications` / `session_prep` categories. Per-query context isolation; per-tenant Qdrant collection isolation. OpenAI Moderation on inputs and outputs.
- **Excessive agency** — Tool scope is whitelisted and read-only ([ADR-0026](adr/0026-tool-calling-scope-and-injection-defense.md)); writes go through `ai_drafts` review queue per [ADR-0053](adr/0053-ai-integration-patterns.md), never direct.
- **Overreliance** — Every answer carries source attribution. Grounding-check node falls back when retrieval confidence is low.

Every AI request is logged with intent category, moderation result, retrieval document count, confidence score, token counts, and cost. Langfuse captures per-generation traces correlated with Jaeger via shared `trace_id`. Anomalies surface as alerts.

## Evolution

Deployment topology is planned in three phases; the MVP implements Phase A.

**Phase A — MVP active-active.** A three-host setup across three different countries, with all nine services running on each host per [ADR-0031](adr/0031-active-active-application-deployment.md). Patroni-managed Postgres HA with database-per-service inside the shared cluster (per [ADR-0072](adr/0072-database-per-service.md)). One RabbitMQ cluster with a node on each host (quorum queues, no federation). Vault three-node Raft cluster. Cloudflare LB does geo-steering. `User.home_region` is recorded but does not yet affect application routing.

**Phase B — Regional shard split.** When sustained traffic in a non-EU region justifies it (US-resident users on Host B, India-resident users on Host C), the regional secondary becomes a true production write-instance holding only that region's residents' data. The API gateway routes by the `region` claim in the JWT (`User.home_region ∈ {eu, us, ap}`). A per-service transactional outbox plus Debezium replicates catalog data from EU primary to regional secondaries over the RabbitMQ event bus with eventual consistency ([ADR-0087](adr/0087-multi-region-data-residency.md), [ADR-0079](adr/0079-rabbitmq-topology.md)). The outbox is a Postgres table written in the same transaction as the domain change — Redis is auxiliary and fail-open here, which is the wrong durability class for replication.

**Phase C — Full geo-split.** When commercial expansion justifies further regional separation (e.g., dedicated APAC region beyond India, or Latin America), additional regions are added. Each region hosts its own writes; catalog replication continues via the outbox bus.

**Beyond:** the multi-tenant SaaS model opens further evolution paths — e.g. dedicated infrastructure per enterprise-tier tenant (silo deployment as an option per [ADR-0073](adr/0073-multi-tenancy-organization.md)), tenant-specific custom domains with per-tenant origin certificates, tenant-scoped observability dashboards. These are deferred until commercial demand justifies them.

The engineering cost of these evolutions is deliberately front-loaded: putting `tenant_id` and `home_region` on every entity in the MVP schema replaces multiple future 15-hour migrations.

## Further reading

- [ARCHITECTURE](ARCHITECTURE.md) — runtime components and how they communicate.
- [ADR index](adr/) — decisions that shaped the system.
- [ROADMAP](ROADMAP.md) — phase-by-phase plan.
- [Quality targets](quality-targets.md) — SLO / SLI / SLA catalogue.
