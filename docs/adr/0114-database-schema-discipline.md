# 0114. Database schema discipline — types, primary keys, foreign keys, naming

- **Status:** Accepted
- **Date:** 2026-05-22
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-22 — Accepted (codifies the schema-design rules already implied across [ADR-0020](0020-uuid-v7-primary-keys.md), [ADR-0073](0073-multi-tenancy-organization.md), [ADR-0074](0074-soft-delete-pattern.md), [ADR-0075](0075-row-level-security.md), [ADR-0009](0009-pricing-model.md), [ADR-0104](0104-timezone-handling-invariant.md) — into one explicit reference document used during code review and migration design).

## Context

The platform has 9 services × per-service database (per [ADR-0072](0072-database-per-service.md)). Across these databases, schema decisions have accumulated as fragmented rules across multiple ADRs:

- UUID v7 primary keys (ADR-0020)
- Multi-tenant `tenant_id` on every business table (ADR-0073)
- Soft-delete `deleted_at` (ADR-0074)
- Row-Level Security policies (ADR-0075)
- Money in minor units (ADR-0009)
- UTC `timestamptz` (ADR-0104)

Without one **canonical reference**, code reviewers cannot point to a single source when rejecting a PR that violates schema discipline. New contributors miss rules. Migrations drift in style across services. This ADR consolidates everything.

## Decision

**The schema-design rules below are mandatory for every new table, column, constraint, and index across all 9 service databases. Violations are blocked at code review. `sqlfluff` config (already in dev dependencies per [pyproject.toml](../../pyproject.toml)) enforces the lintable subset; semantic rules are reviewed by humans.**

The rules are presented as a reference table; rationale is in linked ADRs.

---

### Section 1: Type discipline

#### 1.1 Primary keys

| Concept | Type | Default | Notes |
|---|---|---|---|
| **Entity PK** | `uuid` | `uuid_v7()` | UUID v7 — timestamp-prefixed, sortable, no clustered-index hot-spot per [ADR-0020](0020-uuid-v7-primary-keys.md) |
| **Composite PK** | multi-column UNIQUE | n/a | Junction tables only; never a synthetic id when the natural composite is the identity |

`uuid_v7()` is a Postgres extension (`pg_uuidv7` or `uuid-ossp` with custom function) — chosen for sortability advantage over UUID v4 (cluster-friendly, range-scan-friendly). 16 bytes per row, ~30 bytes string-display.

**Bad pattern**: `BIGSERIAL` PK. Reason: integer PK leaks information (row count visible to clients), creates contention on insert-heavy tables, harder to merge across replicated databases. **Do not use.**

#### 1.2 Foreign keys

| Concept | Type | Notes |
|---|---|---|
| **Foreign key** | `uuid` REFERENCES | Always indexed; always with explicit ON DELETE behaviour |
| **Tenant FK** | `tenant_id uuid NOT NULL REFERENCES tenants(id)` | Required on every business table per [ADR-0073](0073-multi-tenancy-organization.md) |

#### 1.3 Time fields

| Concept | Type | Default | Notes |
|---|---|---|---|
| **Timestamps** | `timestamptz` | `now()` for `created_at` | UTC always per [ADR-0104](0104-timezone-handling-invariant.md). **Never use `timestamp without time zone`.** |
| **Date-only** | `date` | n/a | For calendar dates without time component (birthdays, billing periods) |
| **Time-of-day** | `time` | n/a | Rare; for recurring schedules ("every day at 09:00 local") — pair with timezone column |
| **Interval** | `interval` | n/a | For durations (`booking.duration interval`); avoid storing `seconds_int` in app fields |

**Mandatory columns on every business table**:
- `created_at timestamptz NOT NULL DEFAULT now()`
- `updated_at timestamptz NOT NULL DEFAULT now()` (auto-updated via trigger)
- `deleted_at timestamptz NULL` (soft-delete per [ADR-0074](0074-soft-delete-pattern.md))

#### 1.4 Money

| Concept | Type | Notes |
|---|---|---|
| **Money amount** | `bigint` (minor units) OR `numeric(15,2)` | Minor units (cents/paise/kopecks) is the default; numeric for accumulators where minor-unit precision overflows. **Never `float` or `double precision`** — IEEE 754 rounding causes audit nightmares. |
| **Currency code** | `text` + CHECK | ISO 4217 3-letter (`USD`, `EUR`, `INR`, `RUB`). Use enum if strict whitelist needed. |
| **Tax rate** | `numeric(5,4)` | e.g. `0.1800` for 18% — exact decimal storage |

Per [ADR-0009](0009-pricing-model.md). Examples:

```sql
price_minor bigint NOT NULL CHECK (price_minor >= 0),
currency_code text NOT NULL CHECK (currency_code ~ '^[A-Z]{3}$'),
gst_rate numeric(5,4) NOT NULL DEFAULT 0.1800 CHECK (gst_rate >= 0 AND gst_rate < 1)
```

#### 1.5 Strings

| Concept | Type | Notes |
|---|---|---|
| **Free-form text** | `text` | Postgres `text` and `varchar(N)` are equivalent in storage. Use `text` + CHECK constraints for length, not `varchar(N)` magic numbers. |
| **Email** | `citext` | Case-insensitive comparison out of the box (`citext` extension required) |
| **URL** | `text` + CHECK | `CHECK (url ~ '^https?://')` |
| **Phone** | `text` + CHECK | E.164 format: `CHECK (phone ~ '^\+[1-9][0-9]{7,14}$')` per [libphonenumber](https://github.com/google/libphonenumber) |
| **Country code** | `text` + CHECK | ISO 3166-1 alpha-2: `CHECK (country_code ~ '^[A-Z]{2}$')` |
| **State code** | `text` + CHECK | ISO 3166-2 with country prefix: `CHECK (state_code ~ '^[A-Z]{2}-[A-Z0-9]{1,3}$')` (e.g. `IN-MH`, `US-CA`) |
| **Locale** | `text` + CHECK | BCP 47: `CHECK (locale ~ '^[a-z]{2}(-[A-Z]{2})?$')` (e.g. `en-US`, `hi-IN`, `ru`) |
| **Timezone** | `text` + CHECK against `pg_timezone_names` | IANA TZ identifier (`Asia/Kolkata`, `Europe/Paris`, `America/New_York`) |
| **Slug / handle** | `text` + CHECK | `CHECK (slug ~ '^[a-z0-9][a-z0-9-]{1,63}$')` |

#### 1.6 Booleans, enums, JSON

| Concept | Type | Notes |
|---|---|---|
| **Boolean** | `bool` | Always `bool` — never `int` or `char`. Postgres `bool` is 1 byte, stores TRUE / FALSE / NULL semantically clear. |
| **Enum** | Postgres `CREATE TYPE foo AS ENUM (...)` | For closed sets of values that change rarely. e.g. `booking_status`, `subscription_state`, `home_region` |
| **JSON** | `jsonb` | **Never `json`** — `jsonb` is binary, indexable (GIN), faster |
| **i18n strings** | `jsonb` per [ADR-0013](0013-i18n-via-jsonb.md) | `{"en-US": "Yoga class", "hi-IN": "योग कक्षा"}` |
| **Settings / metadata** | `jsonb` with documented schema | Use sparingly — typed columns preferred. Document schema in column COMMENT. |

**Anti-pattern**: catch-all `jsonb extra_data` on every table for "future fields". This violates purpose-limitation principle ([ADR-0021](0021-compliance-posture.md)). Use only when fields are genuinely tenant-customisable or schemaless by domain.

#### 1.7 Geographic / spatial

| Concept | Type | Notes |
|---|---|---|
| **Lat/lng pair** | `point` (built-in) OR `geometry(Point, 4326)` (PostGIS) | PostGIS for distance queries / radius search at scale |
| **Region polygon** | `geometry(Polygon, 4326)` (PostGIS) | For "find facilities within this neighbourhood" |
| **Distance** | `float8` (meters) | When precomputed |

PostGIS is heavyweight; only enable when geographic search is a concrete requirement. Document in service-level ADR if added.

---

### Section 2: Constraints discipline

#### 2.1 NOT NULL by default

**Default to `NOT NULL`**. Nullable columns are explicit choice with documented reason.

```sql
-- ✅ Correct — explicit NOT NULL
title text NOT NULL,

-- ⚠️ Document rationale for nullable
deleted_at timestamptz NULL,  -- soft-delete sentinel; NULL = active

-- ❌ Wrong — implicit nullable, no reason
description text,
```

When a column is genuinely optional, declare `NULL` explicitly and add a `COMMENT` explaining when NULL means "absent" vs "unset".

#### 2.2 CHECK constraints for domain invariants

Use CHECK constraints to enforce **business rules at the database layer** — defence in depth:

```sql
-- Range validity
duration_minutes int NOT NULL CHECK (duration_minutes BETWEEN 15 AND 480),

-- Format validation
email citext NOT NULL CHECK (email ~ '^[^@]+@[^@]+\.[^@]+$'),

-- Mutually-exclusive flags
CHECK (NOT (is_drop_in AND is_subscription_only)),

-- Date ordering
CHECK (ends_at > starts_at),

-- Soft-delete consistency
CHECK ((deleted_at IS NULL) OR (deleted_reason IS NOT NULL)),
```

Name CHECK constraints explicitly: `CONSTRAINT bookings_duration_valid CHECK (...)`. Anonymous constraints make migrations painful.

#### 2.3 EXCLUDE USING gist for conflict-free ranges

Per [ADR-0004](0004-booking-conflict-detection.md), use `EXCLUDE USING gist` for booking-overlap prevention at DB layer:

```sql
ALTER TABLE bookings
ADD CONSTRAINT bookings_no_overlap
EXCLUDE USING gist (
    resource_id WITH =,
    tstzrange(starts_at, ends_at, '[)') WITH &&
)
WHERE (deleted_at IS NULL AND status IN ('confirmed', 'checked_in'));
```

Database refuses overlapping bookings even if app code is buggy. Critical invariant.

#### 2.4 UNIQUE constraints with partial indexes for soft-delete

Per [ADR-0074](0074-soft-delete-pattern.md), uniqueness must be soft-delete-aware:

```sql
-- ❌ Wrong — fails when soft-deleted email is re-created
CREATE UNIQUE INDEX users_email_unique ON users (tenant_id, email);

-- ✅ Correct — uniqueness only among active rows
CREATE UNIQUE INDEX users_email_unique_active
ON users (tenant_id, email)
WHERE deleted_at IS NULL;
```

#### 2.5 Foreign key ON DELETE behaviour — always explicit

| Pattern | When to use |
|---|---|
| `ON DELETE RESTRICT` (default) | When deletion of parent should be blocked while children exist (e.g. cannot delete `tenant` while `users` exist) |
| `ON DELETE CASCADE` | When children have no meaning without parent (e.g. `booking_attachments` cascade with `booking`) |
| `ON DELETE SET NULL` | When child can survive parent loss (e.g. `booking.cancelled_by_user_id` SET NULL if user deleted) |
| `ON DELETE NO ACTION` | Same as RESTRICT but deferred — rarely needed |

```sql
-- ✅ Correct — explicit ON DELETE
tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
attachment_id uuid REFERENCES attachments(id) ON DELETE CASCADE,
created_by_user_id uuid REFERENCES users(id) ON DELETE SET NULL,

-- ❌ Wrong — implicit RESTRICT, future maintainer wonders
tenant_id uuid NOT NULL REFERENCES tenants(id),
```

#### 2.6 Index on every FK column

Postgres does **not** auto-index FK columns. Without index, `DELETE FROM parent` requires sequential scan of every child table. Add index explicitly:

```sql
CREATE INDEX bookings_tenant_id_idx ON bookings (tenant_id);
CREATE INDEX bookings_user_id_idx ON bookings (user_id);
CREATE INDEX bookings_resource_id_idx ON bookings (resource_id);
```

Multi-column indexes when query patterns warrant: `CREATE INDEX bookings_tenant_resource_idx ON bookings (tenant_id, resource_id, starts_at)` for typical "list bookings for resource X in tenant Y by time" queries.

---

### Section 3: Naming discipline

#### 3.1 Tables

- **`snake_case`**, **plural**: `bookings`, `users`, `tenant_settings`, `payment_intents`
- **Junction tables**: combine both names alphabetically: `tenant_users`, `program_exercises`, `class_attendances`
- **Mart / fact tables** in warehouse: `fct_<domain>` prefix per [ADR-0083](0083-warehouse-star-schema-scd2.md)
- **Dimension tables**: `dim_<domain>` prefix
- **Stage tables in warehouse**: `stg_<source>__<table>`
- **Snapshots (SCD Type 2)**: `snap_<dimension>`

#### 3.2 Columns

- **`snake_case`**, **singular**: `email`, `created_at`, `tenant_id`, `is_active`
- **Primary key**: always `id`
- **Foreign key**: `<referenced_table_singular>_id`: `tenant_id`, `user_id`, `booking_id`
- **Boolean prefix**: `is_<adjective>` or `has_<noun>`: `is_active`, `is_deleted`, `has_completed_onboarding`
- **Timestamp suffix**: `<verb>_at`: `created_at`, `updated_at`, `deleted_at`, `confirmed_at`, `cancelled_at`
- **Counter suffix**: `<noun>_count`: `booking_count`, `attempt_count`
- **Sum/total suffix**: `<noun>_total` or `<noun>_minor` for money: `revenue_minor`, `discount_minor`
- **Avoid abbreviations** unless universally recognised (`url`, `id`, `gst`, `vat` OK; `bkng` NOT OK)
- **Avoid prefixes that duplicate table name**: in `bookings` table, column is `status` not `booking_status` (only exception: when type is enum named `booking_status`)

#### 3.3 Constraints

- **Primary key**: `<table>_pkey` (Postgres default; don't override)
- **Foreign key**: `<table>_<column>_fkey` (Postgres default)
- **Unique constraint**: `<table>_<columns>_unique`: `users_email_unique`
- **Check constraint**: `<table>_<purpose>_check`: `bookings_duration_valid`, `users_email_format`
- **Exclude constraint**: `<table>_<purpose>_excl`: `bookings_no_overlap_excl`
- **Indexes**: `<table>_<columns>_idx` (regular), `<table>_<columns>_unique_idx` (unique non-constraint), `<table>_<columns>_partial_idx` (partial)

#### 3.4 Enums

- Type name: `<concept>_<purpose>` snake_case: `booking_status`, `subscription_state`, `payment_kind`
- Values: `lower_snake_case`: `'requested'`, `'confirmed'`, `'cancelled'`, `'no_show'`

```sql
CREATE TYPE booking_status AS ENUM (
    'requested',
    'confirmed',
    'cancelled',
    'completed',
    'no_show'
);
```

---

### Section 4: Migration discipline

Already covered by [ADR-0007](0007-migration-safety-policy.md): expand-then-contract, no destructive changes inside a single deploy, RLS-aware. Reiterate the highlights:

- **Expand**: add new column nullable, write code to dual-write old + new, deploy
- **Migrate**: backfill new column, switch reads to new
- **Contract**: drop old column, deploy

Migrations live in `sportlegion_<service>/alembic/versions/`. Filename: `YYYYMMDD_HHMM_<short_description>.py` per Alembic auto-generated convention.

Every migration must:
- Be **idempotent** (re-runnable without error)
- Have explicit `upgrade()` and `downgrade()`
- Be **reviewed** for performance impact on existing data (scans, locks)
- Be **documented** if non-obvious

---

### Section 5: RLS and tenancy

Per [ADR-0073](0073-multi-tenancy-organization.md) + [ADR-0075](0075-row-level-security.md), every business table has:

- `tenant_id uuid NOT NULL REFERENCES tenants(id)`
- RLS enabled: `ALTER TABLE bookings ENABLE ROW LEVEL SECURITY;`
- Policy: `CREATE POLICY tenant_isolation ON bookings USING (tenant_id = current_setting('app.current_tenant')::uuid);`

`app.current_tenant` is set via `SET LOCAL` in every transaction by application middleware after JWT validation. PgBouncer transaction-pooling (per [ADR-0072](0072-database-per-service.md)) compatible because `SET LOCAL` is transaction-scoped.

---

### Section 6: Sample table — applying all rules

Reference example showing the discipline:

```sql
CREATE TABLE bookings (
    -- Primary key per ADR-0020
    id uuid PRIMARY KEY DEFAULT uuid_v7(),

    -- Tenant per ADR-0073 + ADR-0075 (RLS applies)
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,

    -- Foreign keys with explicit ON DELETE
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    resource_id uuid NOT NULL REFERENCES resources(id) ON DELETE RESTRICT,
    cancelled_by_user_id uuid NULL REFERENCES users(id) ON DELETE SET NULL,

    -- Time range (per ADR-0003 timestamp range model)
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL CHECK (ends_at > starts_at),

    -- Status enum
    status booking_status NOT NULL DEFAULT 'requested',

    -- Money in minor units per ADR-0009
    price_minor bigint NOT NULL CHECK (price_minor >= 0),
    currency_code text NOT NULL CHECK (currency_code ~ '^[A-Z]{3}$'),

    -- Idempotency key per ADR-0005
    idempotency_key text NULL,

    -- Mandatory timestamp triplet
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz NULL,
    deleted_reason text NULL,
    CONSTRAINT bookings_soft_delete_consistency
        CHECK ((deleted_at IS NULL) = (deleted_reason IS NULL))
);

-- Indexes on FK columns
CREATE INDEX bookings_tenant_id_idx ON bookings (tenant_id);
CREATE INDEX bookings_user_id_idx ON bookings (user_id);
CREATE INDEX bookings_resource_id_idx ON bookings (resource_id);

-- Composite index for typical query
CREATE INDEX bookings_tenant_resource_starts_idx
    ON bookings (tenant_id, resource_id, starts_at);

-- Unique on (tenant, idempotency_key) when present
CREATE UNIQUE INDEX bookings_idempotency_unique
    ON bookings (tenant_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL AND deleted_at IS NULL;

-- Conflict-free booking per ADR-0004
ALTER TABLE bookings
ADD CONSTRAINT bookings_no_overlap_excl
EXCLUDE USING gist (
    resource_id WITH =,
    tstzrange(starts_at, ends_at, '[)') WITH &&
)
WHERE (deleted_at IS NULL AND status IN ('confirmed', 'checked_in'));

-- RLS per ADR-0075
ALTER TABLE bookings ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON bookings
    USING (tenant_id = current_setting('app.current_tenant')::uuid);
```

This example is the **gold standard** — all new tables aim for this completeness.

---

### Linting and enforcement

- **`sqlfluff`** in dev dependencies (per [pyproject.toml](../../pyproject.toml)) — linter for SQL style, formatting, dialect-specific rules. Runs in pre-commit and CI.
- **Custom semantic linter** (planned `ops/scripts/check_schema_discipline.py`) — checks for:
  - Tables without `tenant_id` (warn + require explicit suppression comment for system tables)
  - Tables without `created_at / updated_at / deleted_at` triplet
  - Columns without explicit NOT NULL or NULL declaration
  - FK columns without indexes
  - Tables without RLS enabled (when `tenant_id` present)
- **Code review checklist** — `CONTRIBUTING.md` includes "schema PR checklist" referring to this ADR

## Consequences

**Easier:**

- **One source of truth** for schema discipline — code reviews reference this ADR
- **Consistent feel** across 9 service databases — junior contributor can read `bookings` and predict `payments` shape
- **Defence in depth** — DB-layer constraints catch what app code might miss
- **Migration safety** — naming + structure discipline reduces "wait, which constraint did we name?" surprises
- **Audit-ready** — auditors / DBAs can read the schema and trust the invariants

**Harder:**

- **Verbosity** — every column declaration is fully spelled out; less concise than minimum-viable
- **Initial migration cost** — first migration to bring legacy tables to discipline is real work
- **Tooling investment** — custom semantic linter requires writing
- **Pre-existing services** that violate rules need refactor sprint to align — accepted as schema-debt to pay down

## Alternatives considered

### Per-service schema autonomy (no cross-service rules)

Decision rejected — for a unified platform with cross-service event taxonomy and cross-service warehouse loading, schema consistency across services is a load-bearing convention.

### Use Postgres `varchar(N)` with strict length limits

Decision rejected — `varchar(N)` and `text` have identical storage; length limits should be CHECK constraints when needed, not data-type magic numbers. CHECK constraint can be relaxed without table rewrite.

### Use serial / bigserial PKs for performance

Decision rejected per [ADR-0020](0020-uuid-v7-primary-keys.md). UUID v7 mitigates the historical UUID v4 performance concerns (sortable, cluster-friendly). Information-leak via serial PKs is real risk.

### Snake_case naming optional (allow camelCase)

Decision rejected — Postgres folds unquoted identifiers to lowercase; camelCase requires double-quoting everywhere. Snake_case is the Postgres-idiomatic style.

### Skip CHECK constraints, validate in application

Decision rejected — defence in depth requires DB-layer enforcement. Application validation can be bypassed by direct DB access (admin tools, migrations); CHECK cannot.

### ORM-only schema management (no manual SQL discipline)

Decision rejected — Alembic generates SQL; the SQL ends up in version control regardless. Discipline applies to the generated SQL just as much as to hand-written.

## See also

- [ADR-0003](0003-timestamp-range-slot-model.md) — timestamp ranges for booking model
- [ADR-0004](0004-booking-conflict-detection.md) — EXCLUDE USING gist constraint
- [ADR-0005](0005-idempotency-via-sha256-keys.md) — idempotency key column convention
- [ADR-0007](0007-migration-safety-policy.md) — migration safety
- [ADR-0009](0009-pricing-model.md) — money types
- [ADR-0011](0011-interaction-log-vs-audit-log.md) — audit log table shape
- [ADR-0013](0013-i18n-via-jsonb.md) — i18n JSONB convention
- [ADR-0020](0020-uuid-v7-primary-keys.md) — UUID v7 PK rationale
- [ADR-0072](0072-database-per-service.md) — per-service database
- [ADR-0073](0073-multi-tenancy-organization.md) — `tenant_id` requirement
- [ADR-0074](0074-soft-delete-pattern.md) — soft-delete pattern
- [ADR-0075](0075-row-level-security.md) — RLS enforcement
- [ADR-0083](0083-warehouse-star-schema-scd2.md) — warehouse fact/dim naming
- [ADR-0104](0104-timezone-handling-invariant.md) — UTC `timestamptz` everywhere
- [ADR-0115](0115-database-role-design.md) — role discipline (sister ADR)
