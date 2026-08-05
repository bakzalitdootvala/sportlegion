# 0115. Database role design — per-service Postgres roles + Vault dynamic credentials

- **Status:** Accepted
- **Date:** 2026-05-23
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-23 — Accepted (formalises the Postgres role model implied by [ADR-0072](0072-database-per-service.md) + [ADR-0077](0077-secrets-management-vault.md) + [ADR-0075](0075-row-level-security.md); makes the role-per-purpose hierarchy explicit so every service implements it the same way).

## Context

Of the nine services, **seven own a relational database** (per [ADR-0072](0072-database-per-service.md)); `sportlegion_ai` and `sportlegion_bot` hold no relational state. Each of those seven databases needs **multiple roles** because different concerns require different permissions:

- **Application runtime** needs `SELECT/INSERT/UPDATE/DELETE` on owned tables — but **not** `CREATE/DROP/ALTER` (schema changes are migration-time, not runtime)
- **Migrations (Alembic)** need `CREATE/DROP/ALTER` — but **only when migrating**, not during normal request handling
- **Read-only consumers** (warehouse loaders, DPO audit queries, admin reporting) need `SELECT` — never write
- **Vault** needs `SUPERUSER` on the database to create/drop temporary credentials on demand

Without explicit role separation:
- A SQL injection in app code could `DROP TABLE users`
- A compromised migration credential could exfiltrate from any database
- Warehouse-loader service running with `app` credentials would be unable to assert read-only intent
- DPO audit-access would require `app` credentials, with audit-trail noise

[ADR-0072](0072-database-per-service.md) and [ADR-0077](0077-secrets-management-vault.md) imply this separation but never spell out the role inventory. This ADR closes the gap.

## Decision

**Each service database has four standard role kinds — `app`, `migration`, `readonly`, `owner`. Vault Database secret engine issues dynamic credentials for each kind on demand. Concrete role names follow `{service}_{kind}` pattern. Permissions are explicit. RLS policies apply to `app` and `readonly` roles to maintain tenant isolation regardless of credential kind.**

### Standard role inventory per database

For each `sportlegion_{service}_db`:

| Role | Permissions | Used by | Lifetime |
|---|---|---|---|
| **`{service}_app`** | `SELECT, INSERT, UPDATE, DELETE` on owned tables; `USAGE` on sequences and types; **NO** `CREATE/DROP/ALTER` | Service runtime (FastAPI workers) | Vault dynamic creds, 24h TTL |
| **`{service}_migration`** | `CREATE, DROP, ALTER, TRUNCATE` on schema; superset of `app` permissions | Alembic migration runs only | Vault dynamic creds, **15min TTL** (migrations are short-lived) |
| **`{service}_readonly`** | `SELECT` on owned tables; `USAGE` on sequences | Warehouse loaders, DPO audit, admin reporting | Vault dynamic creds, 1h TTL |
| **`{service}_owner`** | All privileges; ability to create temporary roles | Vault itself (master role for dynamic creds) | Static credential in Vault — never used by any service directly |

### Concrete role names

| Database | `app` role | `migration` role | `readonly` role | `owner` role |
|---|---|---|---|---|
| `sportlegion_booking_db` | `booking_app` | `booking_migration` | `booking_readonly` | `booking_owner` |
| `sportlegion_payments_db` | `payments_app` | `payments_migration` | `payments_readonly` | `payments_owner` |
| `sportlegion_notifications_db` | `notifications_app` | `notifications_migration` | `notifications_readonly` | `notifications_owner` |
| `sportlegion_search_db` | `search_app` | `search_migration` | `search_readonly` | `search_owner` |
| `sportlegion_warehouse_metadata_db` | `warehouse_app` | `warehouse_migration` | `warehouse_readonly` | `warehouse_owner` |
| `sportlegion_realtime_db` | `realtime_app` | `realtime_migration` | `realtime_readonly` | `realtime_owner` |
| `sportlegion_marketing_db` | `marketing_app` | `marketing_migration` | `marketing_readonly` | `marketing_owner` |

Seven databases, not nine. `sportlegion_ai` and `sportlegion_bot` hold no relational store — AI state lives in Qdrant plus object storage, bot state in Redis, per [ADR-0072](0072-database-per-service.md). Neither service has a `database_url` setting, and the role pattern above is deliberately not instantiated for them: a role set for a database nobody creates is an invitation to create it by accident.

Plus **cross-database read-only roles** for warehouse loaders (one per source service):

| Role | Database | Purpose |
|---|---|---|
| `warehouse_source_booking_ro` | `sportlegion_booking_db` | Warehouse loads from booking via Debezium CDC + occasional direct queries |
| `warehouse_source_payments_ro` | `sportlegion_payments_db` | Warehouse loads from payments |
| `warehouse_source_notifications_ro` | `sportlegion_notifications_db` | Warehouse loads from notifications |
| `warehouse_source_marketing_ro` | `sportlegion_marketing_db` | Warehouse loads from marketing |
| `warehouse_source_search_ro` | `sportlegion_search_db` | Warehouse loads from search |

No AI or bot entries: those services have no database to read from. What the warehouse wants from them arrives as events on the bus, not as rows.

Plus **DPO cross-service audit role** for compliance access:

| Role | Database | Purpose |
|---|---|---|
| `dpo_audit_ro` | All databases | DPO can `SELECT` for breach investigation, audit fulfilment, regulator-compliance queries |

**`platform_admin_ro`** for ops-level read access (deferred — only needed when admin tooling lands).

### Permissions detail per role

#### `{service}_app`

```sql
GRANT CONNECT ON DATABASE sportlegion_booking_db TO booking_app;
GRANT USAGE ON SCHEMA public TO booking_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO booking_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO booking_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO booking_app;

-- Future-proof: apply to tables created later
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO booking_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO booking_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT EXECUTE ON FUNCTIONS TO booking_app;

-- Explicit denies via NO INHERIT + role attributes
ALTER ROLE booking_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
ALTER ROLE booking_app CONNECTION LIMIT 60;  -- backpressure
```

#### `{service}_migration`

```sql
GRANT CONNECT ON DATABASE sportlegion_booking_db TO booking_migration;
GRANT ALL PRIVILEGES ON SCHEMA public TO booking_migration;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO booking_migration;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO booking_migration;
GRANT ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public TO booking_migration;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT ALL PRIVILEGES ON TABLES TO booking_migration;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT ALL PRIVILEGES ON SEQUENCES TO booking_migration;

-- Migration role is short-lived but powerful — limit concurrency
ALTER ROLE booking_migration CONNECTION LIMIT 5;
ALTER ROLE booking_migration NOSUPERUSER NOCREATEDB NOCREATEROLE;
```

#### `{service}_readonly`

```sql
GRANT CONNECT ON DATABASE sportlegion_booking_db TO booking_readonly;
GRANT USAGE ON SCHEMA public TO booking_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO booking_readonly;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO booking_readonly;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT ON TABLES TO booking_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO booking_readonly;

ALTER ROLE booking_readonly NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
ALTER ROLE booking_readonly CONNECTION LIMIT 20;
```

#### `{service}_owner`

```sql
CREATE ROLE booking_owner WITH LOGIN PASSWORD 'STORED IN VAULT';
ALTER DATABASE sportlegion_booking_db OWNER TO booking_owner;
ALTER ROLE booking_owner NOSUPERUSER CREATEDB CREATEROLE INHERIT;
-- Owner is used ONLY by Vault Database secret engine to create temporary creds.
-- No service connects with booking_owner directly.
```

#### `dpo_audit_ro`

```sql
-- Created on each service database
CREATE ROLE dpo_audit_ro WITH LOGIN PASSWORD 'STORED IN VAULT';

-- For each service database
GRANT CONNECT ON DATABASE sportlegion_<service>_db TO dpo_audit_ro;
GRANT USAGE ON SCHEMA public TO dpo_audit_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO dpo_audit_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO dpo_audit_ro;

ALTER ROLE dpo_audit_ro NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
ALTER ROLE dpo_audit_ro CONNECTION LIMIT 5;

-- DPO audit access logged via pgaudit extension or explicit middleware
```

### RLS interaction with roles

Per [ADR-0075](0075-row-level-security.md), RLS policies apply to **non-superuser** roles. All four standard roles (`app`, `migration`, `readonly`, `owner`) are non-superuser, so RLS applies to all of them.

For `app` and `readonly`, RLS uses `app.current_tenant` session variable — set by application middleware after JWT validation:

```sql
SET LOCAL app.current_tenant = 'tnt_01HXY...';
-- subsequent queries see only tenant_id matches
```

For `migration` role, RLS is **bypassed** (migrations need to touch all tenants' rows during data migrations). Achieved via `BYPASSRLS` attribute granted to migration role:

```sql
ALTER ROLE booking_migration BYPASSRLS;
```

For `dpo_audit_ro`, RLS is **also bypassed** (DPO needs cross-tenant view for audit). Access is heavily logged.

```sql
ALTER ROLE dpo_audit_ro BYPASSRLS;
```

For `warehouse_source_*_ro`, RLS is **bypassed** for the same reason — warehouse needs all tenants' data for analytical loads, with cross-tenant aggregation purpose.

```sql
ALTER ROLE warehouse_source_booking_ro BYPASSRLS;
```

`app` and `readonly` (when used by tenant-scoped admin) **do not bypass RLS** — they always operate within `app.current_tenant` scope.

### Vault Database secret engine config

For each service-database-role combination, Vault has a **role definition** that issues temporary credentials:

```hcl
# Example: booking_app dynamic creds
vault write database/roles/booking-app \
    db_name=sportlegion-booking \
    creation_statements="\
        CREATE ROLE \"{{name}}\" WITH LOGIN PASSWORD '{{password}}' \
            VALID UNTIL '{{expiration}}' IN ROLE booking_app;" \
    revocation_statements="DROP ROLE IF EXISTS \"{{name}}\";" \
    default_ttl="24h" \
    max_ttl="24h"

# Example: booking_migration dynamic creds (shorter TTL)
vault write database/roles/booking-migration \
    db_name=sportlegion-booking \
    creation_statements="\
        CREATE ROLE \"{{name}}\" WITH LOGIN PASSWORD '{{password}}' \
            VALID UNTIL '{{expiration}}' IN ROLE booking_migration;" \
    revocation_statements="DROP ROLE IF EXISTS \"{{name}}\";" \
    default_ttl="15m" \
    max_ttl="15m"

# Example: warehouse_source_booking_ro dynamic creds
vault write database/roles/warehouse-source-booking-ro \
    db_name=sportlegion-booking \
    creation_statements="\
        CREATE ROLE \"{{name}}\" WITH LOGIN PASSWORD '{{password}}' \
            VALID UNTIL '{{expiration}}' IN ROLE warehouse_source_booking_ro;" \
    default_ttl="1h" \
    max_ttl="1h"
```

Each Vault role is **bound to** a Vault policy (per [ADR-0077](0077-secrets-management-vault.md)) which restricts which AppRole / service identity can request these credentials.

### Service authentication path

End-to-end credential flow at service start:

```
1. Service container starts, has Vault Agent sidecar with AppRole credentials
2. Vault Agent authenticates to Vault (AppRole role-id + secret-id)
3. Vault Agent requests credential: GET /v1/database/creds/booking-app
4. Vault generates: CREATE ROLE "v-approle-booking-app-abc123" 
                    WITH LOGIN PASSWORD '...' VALID UNTIL ... IN ROLE booking_app;
5. Vault returns username + password to Vault Agent
6. Vault Agent writes to /run/secrets/postgres-creds (tmpfs, in-memory)
7. Service reads credentials at startup, opens Postgres connection pool through PgBouncer
8. Vault Agent monitors lease; renews ahead of expiry; on expiry, generates new
9. Postgres connection pool refreshed with new creds (graceful — drain old, open new)
```

Service code never sees a static password. Credentials live for 24h max, then revoked. A compromised service container has at most 24h-worth of usable creds in memory.

### Migration flow

Alembic migration:

```
1. Operator triggers `make migrate svc=booking`
2. Migration script requests `database/creds/booking-migration` from Vault
3. Vault generates: CREATE ROLE "v-token-booking-migration-xyz789" 
                    WITH LOGIN PASSWORD '...' VALID UNTIL +15m IN ROLE booking_migration;
4. Alembic uses these creds to run migrations
5. Migration completes (typical < 5 min)
6. Vault auto-revokes credential on lease expiry (15min)
7. Migration role itself remains in Postgres for next migration
```

CI/CD pipeline does similar: pipeline auth to Vault via OIDC, requests migration creds, runs `alembic upgrade head`, lease expires.

### Audit and observability

- **Vault audit log**: every credential issuance recorded — who requested, when, for which role, lease duration
- **Postgres `pgaudit` extension**: records every query by `dpo_audit_ro` and `*_migration` roles for forensic trail
- **Application-layer audit log** ([ADR-0011](0011-interaction-log-vs-audit-log.md)): every admin action logs the actor + acting role
- **Loki query** (per [ADR-0110](0110-log-storage-loki-clickhouse.md)): `{event="db.role.granted"}` shows credential issuance events

### Local-dev variant

For local development, Vault is mocked via `vault-dev` (Vault in dev mode, in-memory). Static creds in `.env`:

```
SPORTLEGION_BOOKING_DATABASE_URL=postgresql+asyncpg://booking_app:devpassword@localhost:6432/sportlegion_booking_db
```

Local-dev `booking_app` role created by `make migrate svc=booking` bootstrap step. Production never uses static creds.

### What this ADR does not cover

- **Database-level encryption-at-rest** — separate concern (Postgres-level + disk-level via [ADR-0091](0091-disk-reliability-raid1.md))
- **PgBouncer authentication** — PgBouncer trusts internal connections; auth happens at Postgres layer
- **Service mesh-level authorisation** — covered by [ADR-0111](0111-zero-trust-security-posture.md) OPA policies (orthogonal layer above DB roles)

## Consequences

**Easier:**

- **Compromised service has bounded blast radius** — `app` role cannot drop schema, cannot read other services' DBs
- **Migrations have explicit elevation** — `migration` role only used during migrations, audit trail clear
- **Read-only consumers cannot accidentally write** — warehouse loader physically incapable of `INSERT`
- **DPO has dedicated audit lane** — separated from operational query path
- **Vault audit log shows every credential issuance** — provable chain of custody for any DB access
- **Cross-service data exfiltration prevented at DB layer** — booking_app cannot connect to payments_db at all

**Harder:**

- **Operational complexity** — Vault role definitions and Postgres role grants must stay in sync
- **Migration overhead** — every migration triggers a Vault round-trip for credential issuance (small latency, but real)
- **Bootstrap complexity** — initial host setup creates owners, then Vault is enabled, then dynamic creds become primary path
- **Local dev divergence** — local-dev uses static creds; production uses dynamic. Tests must work with both.

## Alternatives considered

### Single role per database (no separation)

Decision rejected — lose all the blast-radius bounds. Compromised app code can drop schema. Migration credential indistinguishable from runtime credential in audit.

### Static credentials with rotation

Decision rejected — Vault dynamic creds are strictly better (no time-of-rotation window where stale creds are still valid; lease expiry is enforced by Vault).

### Per-tenant roles (instead of per-service)

Decision rejected — explosion in role count (tenants × kinds = thousands of roles); RLS already provides tenant isolation at the row level. Per-service is the right granularity.

### Postgres ALTER ROLE-based RLS bypass instead of explicit `BYPASSRLS`

Decision rejected — `BYPASSRLS` is the Postgres-supported clean idiom. Application-level "skip RLS" hacks are fragile.

### Use `pg_roles` set-role pattern instead of distinct credentials

Considered. `SET ROLE booking_migration` from a single connection allows context switching, reducing connection overhead. Decision: **stay with distinct credentials per kind** because the audit clarity (each kind has its own credential lifecycle in Vault audit log) outweighs the connection-pool optimisation.

## See also

- [ADR-0007](0007-migration-safety-policy.md) — migration safety policy
- [ADR-0019](0019-postgres-ha-patroni-etcd.md) — Postgres HA topology
- [ADR-0021](0021-compliance-posture.md) — DPO role context
- [ADR-0072](0072-database-per-service.md) — database-per-service rule
- [ADR-0075](0075-row-level-security.md) — RLS policies that interact with roles here
- [ADR-0077](0077-secrets-management-vault.md) — Vault Database secret engine
- [ADR-0080](0080-service-to-service-auth.md) — service-identity JWT (orthogonal to DB role)
- [ADR-0091](0091-disk-reliability-raid1.md) — disk-level encryption complement
- [ADR-0098](0098-dpdp-act-compliance-posture.md) — DPO role and audit-log obligations
- [ADR-0103](0103-symmetric-warehouse-distribution.md) — warehouse loader uses `warehouse_source_*_ro` roles
- [ADR-0110](0110-log-storage-loki-clickhouse.md) — DB role events logged here
- [ADR-0111](0111-zero-trust-security-posture.md) — OPA policy layer above DB roles
- [ADR-0114](0114-database-schema-discipline.md) — schema discipline (sister ADR)
