# 0073. Multi-tenancy model — tenant = organization (network of locations)

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The original product framing for SportLegion is "one network of fifteen locations across five cities". Under that framing the data model needs **per-location** filtering (a trainer in Paris does not see Mumbai's bookings) but does not need **multi-tenant isolation** in the SaaS sense — there is one tenant: SportLegion itself.

The product positioning has shifted: SportLegion is repositioned as a **multi-tenant SaaS** for **operators of sports-facility networks**. Each operator (each "organization") gets its own logical slice of the system: their own users, their own catalog, their own bookings, their own payments configuration, their own AI-corpus, their own dashboards. Operators are isolated from each other — operator "Dynamo Network" never sees operator "Spartak Network's" data, by design.

This is a different beast from per-location filtering. Locations are subdivisions *within* a tenant. Tenants are the top-level isolation boundary. The data model and the security model both need to encode this.

The multi-tenancy literature distinguishes three implementation strategies, with very different consequences:

1. **Pool model** — one shared database, every business table has `tenant_id`, every query filters on it. Cheapest. Most error-prone — one missed `WHERE tenant_id = ?` is a cross-tenant data leak.
2. **Bridge model** — one shared database, `tenant_id` everywhere *plus* Postgres Row-Level Security (RLS) policies that enforce filtering at the database level. Cheap, with strong defence-in-depth. Slightly more operational complexity around session-variable management.
3. **Silo model** — one database per tenant. Strongest isolation. Most expensive — operationally and at the connection-pool level. Reasonable for low-tenant-count enterprise plans, prohibitive for hundreds of tenants.

The nine-service architecture in [ADR-0071](0071-service-decomposition-nine-services.md) and the database-per-service decision in [ADR-0072](0072-database-per-service.md) further constrain the choice. Each service has its own database; if we silo-per-tenant we get N tenants × M services databases, which is operationally untenable at the reference deployment's scale. The pool-or-bridge choice is the relevant decision.

The three-tier subdivision question: what *exactly* is a tenant?

- **Tenant = location.** Each of the 15 facilities is a tenant. Wrong scope — a single operator running a network of locations needs to see all their locations together; locations are sub-entities, not isolation boundaries.
- **Tenant = organization (network).** Each operator who licenses SportLegion is one tenant. Their network of locations sits inside their tenant slice. This matches the SaaS positioning.
- **Tenant = network of locations with hierarchical sub-tenants.** An organization can have multiple sub-organizations (e.g. franchises) with shared catalog but separate financial accounts. Powerful but complex; rarely needed at this stage.

## Decision

The tenancy model is **bridge-mode multi-tenancy with tenant = organization (a network of locations)**.

- A single tenant (`Tenant` entity) represents one operator (one customer of the SportLegion SaaS).
- Each tenant owns a set of locations, users, services, bookings, payments, audit records, etc.
- Implementation uses **`tenant_id` on every business table** in every service's database, *plus* **Postgres Row-Level Security policies** that enforce the filter at the database level.
- The current-tenant context is propagated via JWT (claim `tnt`) and applied per-transaction via `SET LOCAL app.current_tenant = '<uuid>'`.
- Cross-tenant operations are forbidden by default. Platform-level operations (billing the operator, running cluster-wide diagnostics) use a separate `platform_admin` role that explicitly bypasses RLS via `BYPASSRLS` privilege — used sparingly and audited.

### What `tenant_id` means concretely

Every business table in every service database gets a `tenant_id UUID NOT NULL` column. Examples:

- `booking.users(id, tenant_id, email, ...)`
- `booking.bookings(id, tenant_id, user_id, service_id, ...)`
- `payments.payment_intents(id, tenant_id, booking_id, amount_minor, ...)`
- `notifications.deliveries(id, tenant_id, recipient_id, channel, ...)`
- `search.search_logs(id, tenant_id, query, results_count, ...)`

Foreign keys that span tables already inside one service include `tenant_id` in the constraint:
`FOREIGN KEY (tenant_id, user_id) REFERENCES users(tenant_id, id)`. This makes it physically impossible to FK a booking to a user from another tenant.

Unique constraints are scoped to `tenant_id`:
`UNIQUE (tenant_id, email)` instead of `UNIQUE (email)`. The same email can register in two different tenants — they are different products with different UX.

### Tenant identity in JWT

The auth flow from [ADR-0014](0014-auth-jwt-rotation.md) is extended: every issued JWT includes `tnt` claim with the user's tenant UUID. Auth middleware extracts `tnt` and stores it in `request.state.tenant_id`. Database middleware sets `SET LOCAL app.current_tenant = '<uuid>'` at the start of each transaction.

A user belongs to exactly one tenant. Cross-tenant identity (one human with accounts in two tenants) is modelled as two separate `User` rows with different `tenant_id`. They share an external identity (e.g. same Google account, same Apple ID) but have separate JWTs, separate session histories, separate audit trails.

### Row-Level Security policies

Per [ADR-0075](0075-row-level-security.md), every business table in every service database has an RLS policy:

```
CREATE POLICY tenant_isolation ON {table}
  FOR ALL TO {service}_app
  USING (tenant_id = current_setting('app.current_tenant')::uuid);
```

The application *should* always filter by `tenant_id` in SQL (defence-in-depth). RLS is the safety net — even if the developer forgets the filter, Postgres still enforces it.

### Tenant entity

A new `tenant` table lives in the **booking** database (since booking owns the canonical user/identity model):

`tenant(id, name, slug, status, billing_email, plan_code, created_at, suspended_at, deleted_at)`

`status ∈ {active, trial, suspended, cancelled}` controls platform-level access. A `suspended` tenant's users cannot log in (auth middleware rejects with 402 Payment Required); their bookings are read-only until reactivation; their data is preserved per the per-plan retention policy.

Other services do not have a `tenant` table — they reference tenant by UUID and trust that booking is the source of truth for tenant lifecycle. Tenant-status events (`tenant.suspended`, `tenant.reactivated`, `tenant.cancelled`) flow through RabbitMQ to all services that need to react.

### Platform-level operations

Operations that span tenants (cluster-wide warehouse aggregations for cost reporting, platform-level monitoring, internal admin tooling) use the `platform_admin` user, which has `BYPASSRLS` privilege. This user is:

- Two-person-rule for any write operation, per [ADR-0038](0038-secrets-rotation-policy.md)
- Logged at the database level into a separate audit channel
- Never used by application code — only by operational tooling (admin web for SportLegion staff, batch jobs)

### Tenant-scoped resources outside Postgres

Resources outside Postgres (Qdrant collections in AI service, S3 buckets, Redis keyspaces) follow the same isolation principle:

- Qdrant: separate collection per tenant, naming convention `tenant_{uuid}_{purpose}` (e.g. `tenant_abc_corpus`, `tenant_abc_few_shot`)
- S3: bucket prefix per tenant, `s3://sportlegion-uploads/tenant/{uuid}/...`
- Redis: key prefix per tenant, `tenant:{uuid}:fsm:{user_id}`, `tenant:{uuid}:rate_limit:{ip}`

Cross-tenant access is enforced at the application level (each service knows its own tenant context) and audited.

### Migration plan

The phase-1 baseline schema is rewritten to include `tenant_id` from day zero. There is no "legacy single-tenant" data to migrate — the system is in design phase. The only "tenant" in dev/test environments is a fixture tenant `default` (UUID known and seeded) used by integration tests.

When the first real tenant is created in a future production environment, it is via an admin endpoint that:
- Creates the `Tenant` row in booking
- Provisions a Qdrant collection in AI
- Provisions S3 prefix
- Reserves a Redis key prefix
- Publishes `tenant.created` event so all services initialise tenant-scoped resources

### Tenant resolution at request time

Two cases:

1. **Authenticated request.** JWT has `tnt` claim. Auth middleware extracts and sets `request.state.tenant_id`. RLS applies. Trivial.
2. **Unauthenticated request** (public endpoints — landing-page service catalog, registration). The tenant is resolved from the request hostname: `dynamo.sportlegion.com` → tenant `dynamo`, `spartak.sportlegion.com` → tenant `spartak`. A reserved `app.sportlegion.com` is the platform's own marketing site and serves no tenant-scoped data. The hostname-to-tenant mapping is maintained in the booking service and cached in Redis with low TTL.

Multi-domain tenants (a tenant who wants their own custom domain `booking.dynamoclub.ru`) are supported via a `tenant_domain(tenant_id, hostname, verified_at)` table, owned by booking, with DNS-based verification flow.

## Consequences

**Easier:**

- **One isolation model across the whole stack.** The same tenant scoping covers Postgres rows, Qdrant collections, S3 prefixes, and Redis keyspaces — a new resource type inherits the rule instead of inventing its own.
- **Defence-in-depth on cross-tenant leaks.** Application-level filter is the first line; RLS is the second. A common Postgres-multi-tenant horror story (developer forgets `WHERE tenant_id = ?` in a complex query, leaks customer data to another tenant) is technically prevented by RLS even when the bug exists in application code.
- **Future-proof for SaaS commercial model.** If SportLegion ever goes commercial, the data layer already supports per-tenant isolation, billing scoping, suspension, and cancellation flows.
- **Hierarchical sub-tenants are a clean extension.** Adding `parent_tenant_id` later to support franchises is a non-breaking additive change. The current model handles it as future work.

**Harder:**

- **Every business table needs `tenant_id`.** Schema review pass on every Phase 1 / Phase 2 / Phase 3 model. Mechanical but volume-heavy.
- **RLS interaction with PgBouncer transaction pooling.** `SET LOCAL` is the only safe way to set the tenant context in transaction-pooling mode (per [ADR-0075](0075-row-level-security.md)). Forgetting `LOCAL` and using `SET app.current_tenant` causes the variable to leak to whatever other request later picks up that pooled connection — a critical cross-tenant data-leak vulnerability. This is a known footgun and must be enforced via lint rule and code review.
- **JWT must carry `tnt` claim.** Every auth flow (registration, login, refresh, OAuth, Telegram Login) needs to encode tenant. Tenant-resolution logic (especially for first-time OAuth registration) needs careful UX work — which tenant does a new Google sign-in belong to?
- **Cross-tenant analytics use the warehouse, not OLTP.** Reports like "platform-wide MRR" or "platform-wide number of active sessions" cannot be answered from booking — they go through the warehouse with `platform_admin` privilege. This is correct architecture but adds an indirection.
- **Test fixtures must include tenant context.** Every integration test creates a tenant, sets `app.current_tenant`, and operates within. Cross-tenant tests (verifying that tenant A cannot see tenant B's data) become a mandatory test category.
- **Operational visibility on per-tenant cost.** Eventually the platform must answer "how much is this tenant costing us in compute / storage / LLM tokens" — needs metric labels to include `tenant_id`. Cardinality concern at scale (many tenants × many metrics = high label cardinality in Prometheus); managed via aggregation rules.

## Alternatives considered

### Pool mode (no RLS)

Cheapest implementation: every business table has `tenant_id`, every query is expected to filter on it. No database-level enforcement. Decision rejected because:

- Single-developer projects under time pressure are exactly where the "I forgot the filter" bug happens
- Code review and tests catch many such bugs but not all — RLS is a backstop that catches *every* such bug at the database boundary
- The marginal cost of RLS (session variable, policy DDL) is low; the marginal benefit (one whole class of vulnerability eliminated) is enormous

The defence-in-depth argument from [ADR-0002](0002-service-boundaries.md) ("auth on gateway *and* on services") applies identically: tenant filter in app layer *and* in DB layer.

### Silo mode (database per tenant)

Strongest isolation: each tenant has its own physical Postgres database (or schema). Decision rejected because:

- Combined with [ADR-0072](0072-database-per-service.md) database-per-service, the matrix is N tenants × 5 services = 5N databases. At 100 tenants this is 500 databases per Patroni cluster — operationally untenable
- Migrations replay across hundreds of databases on every release — slow, error-prone, observability-hell
- Backup matrix multiplies similarly
- Connection-pool fragmentation at PgBouncer level
- Tenant onboarding becomes a heavyweight provisioning operation (create databases, run migrations, set up backups) instead of a row insert

Silo is the right choice for enterprise-tier customers with regulatory requirements that demand physical isolation. SportLegion is not in that segment at this stage. If a future enterprise tier needs silo, it becomes a *deployment option* per tenant, not the default.

### Tenant = location

Considered briefly. Rejected because locations are *sub-entities of an operator*, not isolation boundaries. An operator running fifteen locations needs unified accounting across them; framing each location as a tenant breaks that view.

### Tenant = sub-organization (franchise model)

Hierarchical: a parent tenant owns multiple sub-tenants (franchisees) who share catalog and brand but have separate financials. Useful for chain franchises. Decision: deferred. The current model (`tenant = organization`) extends naturally to add `parent_tenant_id` later when a real franchise customer surfaces. Premature complexity now.

### Schema-per-tenant within a service database

Each tenant gets its own Postgres schema inside the per-service database. Considered, rejected because:

- Migration replay-per-schema problem (same as silo, just one level down)
- Cross-tenant aggregation (warehouse needs to read across schemas) becomes an N-way UNION ALL — slow, fragile
- Connection-pool fragmentation at PgBouncer (search_path per session) breaks transaction pooling

Schema-per-tenant is a legitimate pattern for legacy multi-tenant systems migrating away from pool mode. For green-field bridge mode, RLS is the cleaner answer.
