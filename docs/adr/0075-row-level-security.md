# 0075. Row-Level Security policies for tenant isolation

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The multi-tenancy model in [ADR-0073](0073-multi-tenancy-organization.md) puts `tenant_id` on every business table and assumes that every query filters on it. The application layer carries the discipline: ORM-generated queries always include `WHERE tenant_id = ?`, request middleware sets `request.state.tenant_id` from the JWT `tnt` claim, code review enforces filter discipline.

This is necessary but **not sufficient**. The historical pattern in pool-mode multi-tenant SaaS systems is dotted with cross-tenant data-leak incidents traced back to:

- A junior developer writing a raw SQL query for a one-off report and forgetting the filter
- An ORM-generated query that bypasses the global filter due to a corner case (joins through unfiltered relations, recursive CTEs, etc.)
- An emergency hotfix that uses raw SQL "just for now" and ships without tenant scoping
- A complex aggregation query where `tenant_id` is not on the join column and the developer forgets to add it
- A new endpoint that a developer wires up before fully understanding the multi-tenant filter conventions

Each of these is technically a bug, and each is fixable in code review. But each is *also* the kind of bug that ships to production, and the consequence — one tenant's data appearing in another tenant's UI — is severe (regulatory liability, customer trust, lawsuit risk).

The defence-in-depth answer is **Postgres Row-Level Security**: the database itself enforces the tenant filter, regardless of what the application code does. Even if a developer writes raw SQL with no `WHERE tenant_id`, Postgres silently appends the filter from the policy. The bug becomes "that report shows no data" instead of "that report leaks customer data".

RLS comes with operational subtleties — particularly its interaction with PgBouncer transaction pooling and with platform-admin operations that legitimately need cross-tenant access. The decision needs to address these explicitly.

## Decision

Postgres Row-Level Security is enabled on every business table in every service database, with policies that scope rows by `tenant_id`. The current-tenant context is set per-transaction via `SET LOCAL app.current_tenant = '<uuid>'`, sourced from the request's authenticated tenant.

### Enabling RLS on a table

For every business table the bootstrap migration includes:

```
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON {table}
  FOR ALL
  TO {service}_app
  USING (tenant_id = current_setting('app.current_tenant')::uuid)
  WITH CHECK (tenant_id = current_setting('app.current_tenant')::uuid);
```

`FORCE ROW LEVEL SECURITY` ensures the policy applies even to the table owner (otherwise Postgres bypasses RLS for owner roles, which is a footgun). The `USING` clause filters reads; `WITH CHECK` filters writes — preventing a query like `INSERT ... (tenant_id) VALUES (other_tenant_uuid)`.

### Setting the tenant context

The middleware that runs at the start of every authenticated request:

1. Extracts `tnt` claim from JWT
2. Stores in `request.state.tenant_id`
3. At the start of every database transaction (in the SQLAlchemy session-begin hook), executes `SET LOCAL app.current_tenant = '{uuid}'::text` — the cast in the policy converts back to UUID

`SET LOCAL` is critical: it scopes the variable to the current transaction. When the connection is returned to the PgBouncer pool, the variable is unset, so subsequent transactions on the same connection do not inherit the previous tenant context.

### Why `SET LOCAL` and not `SET`

In PgBouncer's transaction-pooling mode (per [ADR-0072](0072-database-per-service.md)):

- A connection is bound to a transaction, not a session
- After `COMMIT` or `ROLLBACK` the connection returns to the pool
- The next transaction (potentially for a different tenant) gets that same connection

`SET app.current_tenant = ...` (without `LOCAL`) sets a *session-scoped* variable. Session lifetime in transaction pooling is undefined and unpredictable. The variable would persist across the boundary into another tenant's transaction. This is a **critical cross-tenant data-leak vulnerability** — Tenant A's `SET` followed by Tenant B's transaction means Tenant B sees Tenant A's data.

`SET LOCAL` scopes the variable to the current transaction. When the transaction ends, the variable is gone. Pooling reset semantics are correct.

This footgun is enforced by:

- **Lint rule** in CI that rejects any `SET ` (without `LOCAL`) in application code targeting `app.*` settings
- **Integration test** that opens two transactions on the same physical connection and asserts no tenant-context leakage
- **Database-side check** — `pg_settings` audit on `app.current_tenant` confirms `context = 'user'` (per-user, not per-session retained)

### Service-app role and BYPASSRLS

Each service's application user (`booking_app`, `payments_app`, etc.) does **not** have `BYPASSRLS`. This means:

- Application queries are subject to RLS
- Even if the developer crafts a raw SQL query that joins across tenant boundaries, RLS filters out rows that don't match `app.current_tenant`
- If `app.current_tenant` is unset (e.g. unauthenticated background job), every business-table query returns **zero rows** — the policy fails closed

For initial setup, migrations, and DDL operations, a separate `{service}_migrations` user has DDL privileges plus `BYPASSRLS`. This user is used by Alembic and never by the running application. Migration-time data manipulation that legitimately needs to span tenants (e.g. backfill operations after schema changes) is performed under this role, with a clear audit trail.

### Platform-admin operations

The `platform_admin` user (per [ADR-0073](0073-multi-tenancy-organization.md)) has `BYPASSRLS` privilege:

```
ALTER ROLE platform_admin BYPASSRLS;
```

Platform admin is used for:

- Cluster-wide warehouse aggregations
- Cross-tenant operational queries (cost reporting, capacity planning)
- Emergency intervention (data corruption recovery, support cases requiring cross-tenant visibility)

Use of `platform_admin` is:

- Two-person-rule for any write operation per [ADR-0038](0038-secrets-rotation-policy.md)
- Logged at the database level via `pg_stat_activity` snapshots into a separate audit pipeline
- Never used by application code — reserved for operational tooling and platform admins

### Per-table policies vs per-database policies

RLS is policy-on-table, not policy-on-database. Each business table needs its own policy. The standard policy template is identical across all tables (`tenant_id = current_setting('app.current_tenant')::uuid`), so a migration-helper macro is used to apply it consistently. Tables that have different access patterns (e.g. `templates` in notifications service that are sometimes shared across tenants — system templates) override with custom policies.

### Tables exempt from tenant RLS

Some tables are not tenant-scoped:

- **`tenant`** in booking — the table that *defines* tenants. Naturally has no `tenant_id` column. Access is via `platform_admin` or via tenant-scoped queries that select `WHERE id = current_setting('app.current_tenant')::uuid` (a tenant can read its own tenant row).
- **`tenant_domain`** in booking — same reasoning.
- **System templates** in notifications — templates that are shared across all tenants (e.g. system-wide announcements). Marked with `is_system = TRUE` and accessible by all tenants. Custom policy: `tenant_id = current_setting('app.current_tenant') OR is_system = TRUE`.
- **Sport catalog** in booking — fundamentally global. The sport-catalog seed data from [ADR-0061](0061-sport-catalog.md) is not tenant-scoped; every tenant reads the same canonical sport list. The `sport` table has no `tenant_id`.

These tables are explicitly enumerated and reviewed; new tables default to having `tenant_id` and RLS unless an exemption is justified in code review.

### Soft-delete interaction

Soft-delete from [ADR-0074](0074-soft-delete-pattern.md) is *not* enforced by RLS — it is enforced by the ORM-default filter. The reasoning:

- Soft-deleted rows often need to be visible to admins (within their tenant) for restoration flows
- A unified RLS policy would over-block: showing zero results to admins when they expect to see the soft-deleted row
- Enforcing soft-delete via RLS would also create a class of bugs where admin restoration fails because the policy filters out the row

The split-of-responsibility: **RLS enforces tenant isolation; ORM enforces soft-delete**. A future audit-grade enhancement could add an admin-flag-aware RLS policy, but at this scale that is over-engineering.

### Migration management

The Alembic migrations for each service include:

- Initial RLS-enabling migration: `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` for every business table
- Per-table policy migration: `CREATE POLICY tenant_isolation ON ...`
- Helper script in `tools/rls_audit.py` (run in CI) that lists every business table without RLS or without policy and fails the build

### Testing

Two categories of test are mandatory:

1. **Positive tenant isolation**: insert data for tenant A, set `SET LOCAL app.current_tenant = '<A>'`, query — only A's data returns. Then `SET LOCAL app.current_tenant = '<B>'` on a fresh transaction, query — only B's data returns (or nothing if B has no data).

2. **Failure-mode test**: do *not* set `app.current_tenant`, query a business table, assert zero rows return. Then set to garbage UUID, assert zero rows. Confirms fail-closed behaviour.

A third, more involved test:

3. **Pool isolation test**: in a single connection (no PgBouncer), open transaction T1 for tenant A with `SET LOCAL`, do query, commit. Open transaction T2 for tenant B with `SET LOCAL`, query, commit. Confirm T2 returns only B's data. (Validates that `SET LOCAL` scopes correctly across transactions on the same connection — the failure mode that motivated this whole policy.)

## Consequences

**Easier:**

- **Cross-tenant data leak is now a Postgres-level impossibility** for queries from `*_app` users, regardless of application code quality. The class of bug "I forgot the WHERE tenant_id" is closed at the database boundary.
- **Audit and review is simplified.** "Does this code respect tenant isolation?" is no longer a per-query question — it's "does this code use the application user (yes → RLS protects) or the bypass user (yes → audit closely)".
- **Confidence in raw SQL.** Operational tooling that uses raw SQL via the application user is automatically tenant-safe. Reduces fear of one-off scripts.

**Harder:**

- **`SET LOCAL` discipline is non-negotiable.** Forgetting `LOCAL` is catastrophic. Mitigations: lint rule in CI, integration test, code review checklist. The footgun must be visible to every developer touching this code.
- **Performance considerations.** RLS adds a `WHERE tenant_id = ...` to every query plan. For most queries this is identical to what the application would do anyway; for some pathological cases (large unfiltered scans) Postgres may not push down the filter optimally. Mitigations: ensure `tenant_id` is the leading column in compound indexes, monitor `pg_stat_statements` for plan changes after enabling RLS.
- **Background jobs need explicit tenant context.** Celery tasks, webhook handlers, message-bus consumers don't have a JWT; they must explicitly set `app.current_tenant` from the message payload. A failure to do so means the task does nothing (fail-closed) — annoying but safer than leaking.
- **Migrations get a step.** Every new business table needs its RLS-enable migration plus its policy migration. The `rls_audit.py` CI check catches omissions but adds friction.
- **Debugging by direct DB access requires care.** `psql` connections as `*_app` user that forget `SET LOCAL` see no data. This is correct but disorienting on first encounter — documented in [docs/runbooks/](../runbooks/).
- **`platform_admin` is a high-stakes role.** Loose access to `BYPASSRLS` defeats the whole policy. Two-person-rule and database-level audit are mandatory, not optional.

## Alternatives considered

### Application-only enforcement, no RLS

The pool-mode approach: trust the ORM-default filter and code review. Decision rejected because:

- The class of bug is real and recurrent in production systems
- The cost of RLS is modest; the cost of one cross-tenant leak incident (regulatory, reputational) is enormous
- Defence-in-depth is the consistent answer in this codebase ([ADR-0002](0002-service-boundaries.md): auth on gateway *and* on services); RLS is the data-layer equivalent

### Schema-per-tenant for true isolation

Each tenant gets a Postgres schema. Already analysed and rejected in [ADR-0073](0073-multi-tenancy-organization.md): operationally untenable at the per-service-database × per-tenant matrix.

### Filtering via a database view

Define `v_users` as `SELECT * FROM users WHERE tenant_id = current_setting(...)`, application reads from views only. Considered, rejected because:

- Application now has two interfaces to maintain (table + view)
- Writes still go to the underlying table — RLS on `INSERT`/`UPDATE` is still needed
- Views with RLS-equivalent logic are essentially RLS with extra steps

RLS does the right thing as the primary mechanism.

### Per-statement tenant injection (PostgreSQL extension)

Some commercial Postgres setups ship with extensions that auto-rewrite queries to inject tenant filter. Rejected because:

- Vendor-lock-in
- Custom Postgres binary or extension is a significant operational burden
- Standard RLS is portable, well-documented, well-understood

### MySQL-style "filter at app, audit at DB"

Skip RLS, audit every cross-tenant query post-hoc via slow-query log analysis. Rejected because:

- Catches the leak after it already happened — too late
- Generates false positives for legitimate platform-admin queries
- Defence-in-depth principle prefers prevention over detection
