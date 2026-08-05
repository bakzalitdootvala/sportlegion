# 0007. Migration safety policy: idempotent, expand-contract, zero-downtime

- **Status:** Proposed
- **Date:** 2026-04-03
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-03 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Alembic migrations are the moment where a running system and a new schema meet. Three failure modes show up in practice, each avoidable with a bit of discipline:

1. **Re-running a half-applied migration.** A deploy times out after `op.create_table` succeeds but before `op.create_index` commits. The Alembic version row is not updated. The next deploy runs the migration from scratch and fails on `create_table` because the table already exists.
2. **Breaking clients during a deploy window.** A migration drops a column in the same release that deploys the new code. For a brief moment, the old app instances are still querying the dropped column against the new schema, or vice versa. Errors spike, alerts fire, and the team debugs a self-inflicted incident.
3. **Long blocking statements during a migration.** An `ALTER TABLE ... ADD COLUMN NOT NULL DEFAULT ...` on a multimillion-row table acquires an `ACCESS EXCLUSIVE` lock and blocks all concurrent traffic for the duration. The site is unavailable until the lock releases.

None of these are new problems. Each has a well-understood countermeasure. The purpose of this ADR is to pick the specific patterns and turn them into a policy — so every migration PR is reviewed against the same checklist.

## Decision

### 1. Migrations must be idempotent at the DDL level

Alembic tracks *which* migration ran; it does not track *how far through* a migration got. If a migration interleaves multiple DDL statements and the middle one crashes, the next run starts from the top. So the DDL itself must be safe to re-execute.

In practice this means:

- **CREATE statements are guarded**: `CREATE INDEX IF NOT EXISTS`, `CREATE TABLE IF NOT EXISTS`, `CREATE EXTENSION IF NOT EXISTS`.
- **Enum creation uses `DO` blocks** that catch `duplicate_object`:

  ```sql
  DO $$ BEGIN
    CREATE TYPE booking_status AS ENUM (...);
  EXCEPTION WHEN duplicate_object THEN null;
  END $$;
  ```
- **Python-side migrations that use the SQLAlchemy `Inspector`** guard against re-running:

  ```python
  inspector = sa.inspect(op.get_bind())
  if "bookings" not in inspector.get_table_names():
      op.create_table("bookings", ...)
  ```

- `CREATE EXTENSION` appears once per extension in one dedicated migration, not sprinkled where it happens to be needed.

The goal is not "the second run does nothing" — it is "the second run completes what the first started, without surprises."

### 2. Breaking schema changes follow expand-contract

A breaking change — renaming a column, dropping a column, narrowing a type, changing a NOT NULL constraint — never ships in one migration. It ships in at least two releases:

1. **Expand.** Add the new shape alongside the old one. Both the old and new column exist. Code writes to both; reads prefer the new, fall back to the old. Deploy.
2. **Migrate data.** Backfill the new column. Verify parity. Deploy any code changes that now read exclusively from the new column.
3. **Contract.** Drop the old column once no running version of the application references it.

The same pattern applies to renames (add new column → dual-write → migrate → drop old) and to relaxing NOT NULL (add nullable column → backfill → enforce NOT NULL after backfill completes).

### 3. Every migration is evaluated for locking behaviour

Before a migration lands, the PR description must name the lock class of each DDL operation (Postgres docs table), and state how long it is expected to hold. The reviewer's sanity check is "would I be comfortable running this at peak traffic?"

Two common offenders and their safe forms:

- **Adding a NOT NULL column with a default on a large table**: the unsafe form does a full table rewrite. The safe form is three migrations — add nullable column, backfill in batches, enforce NOT NULL.
- **Adding an index**: `CREATE INDEX CONCURRENTLY` does not take an `ACCESS EXCLUSIVE` lock. Plain `CREATE INDEX` does. Alembic's `op.create_index` defaults to the blocking form; use `postgresql_concurrently=True` for large tables. Concurrent index creation cannot run inside a transaction, so the migration must be marked with `transaction_per_migration = True` or split accordingly.

### 4. Every migration has a tested downgrade

`op.downgrade` must reverse the upgrade. A migration whose downgrade is `pass` is allowed only when the upgrade is genuinely unreversible (DROP COLUMN with data) and the irreversibility is noted in the migration docstring.

A CI check spins up a Postgres container, runs `alembic upgrade head`, then `alembic downgrade -1`, then `alembic upgrade head` again on every migration PR. The cycle must succeed.

### 5. Data-only migrations go through a separate path

Alembic is for schema. Data backfills — especially long ones — run as idempotent scripts invoked by a one-shot Celery job, not as migrations. They accept `--start-id` and `--batch-size`, chunk through the table, and log progress to Prometheus. This keeps migration duration bounded and lets backfills run across multiple deploys.

## Consequences

**Easier:**

- A failed deploy leaves the database in a re-runnable state. The next attempt succeeds without manual surgery.
- Schema changes do not require maintenance windows. The cost is spread across two or three deploys instead of one long blocking one.
- Code review for migrations has a concrete checklist rather than a reviewer's intuition about whether a migration is safe.
- Rolling upgrade under Patroni-managed Postgres (see ADR-0019) works because the schema at any moment is compatible with both the previous and the next code version.

**Harder:**

- Breaking changes take longer in calendar time. A column rename is three merges across a week, not one.
- Data backfills exit the migration framework. This is the right separation of concerns, but it adds a runbook the team has to maintain for each significant backfill.
- Reviewing migrations properly takes non-trivial effort. Copying a previous migration's `op.add_column` without thinking about the lock class is the failure mode.

## Alternatives considered

### Always take a maintenance window

Conceptually simplest: queue up the breaking migration, put a banner on the bot, run it. Acceptable for a weekend-hobby scale, unacceptable as soon as the system is advertised as "running". Rejected because the whole architecture is designed to avoid scheduled downtime — see ADR-0019.

### Assume migrations never fail partway through

They do. Cloud VPS network blips, OOM kills on a migration runner, a deploy pipeline that times out after 30 seconds. A policy that depends on happy-path success has nothing to say when reality arrives.

### Let the ORM handle it (autogenerate)

Alembic's autogenerate is useful for the initial draft but routinely emits unsafe operations (reorder columns via drop+add, miss check constraints, propose unnecessary index rebuilds). Every autogenerated migration must be reviewed and edited by hand before it ships.
