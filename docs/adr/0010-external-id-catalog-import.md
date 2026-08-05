# 0010. Catalog import via external_id mapping

- **Status:** Proposed
- **Date:** 2026-04-06
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-06 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Real gyms already run on something — a legacy CRM, a spreadsheet, a point-of-sale system, a competitor's SaaS. When a gym joins the network, its catalogue of services, trainers, working hours, and historical prices has to come in from whatever it was running on, and the import has to be re-runnable as the source of truth keeps getting updated on the outside for the first few weeks.

The naive import ("read the CSV, insert rows") works once. The second run either inserts duplicates or fails on a unique constraint. The third run, after the source CSV adds a new column, silently fills the new column as `NULL` on old rows and `value` on new ones, creating a schema-correctness problem nobody sees until reports diverge.

An import pipeline that survives contact with reality needs three properties:

1. **Idempotent** — re-running the import with the same source produces the same database state, not duplicate rows.
2. **Reconciling** — it can detect that an entity exists upstream but is missing here (insert), exists on both sides (update), or exists here but was deleted upstream (soft-delete or flag).
3. **Traceable** — for any row in our database, you can answer "where did this come from?" without reading commit history.

These properties depend on every importable entity carrying an identifier that is stable across imports and meaningful outside our system.

## Decision

Every catalog entity has an `external_id` column plus an `external_source` label, and the pair `(external_source, external_id)` is unique within each table.

```sql
ALTER TABLE services
  ADD COLUMN external_source text,
  ADD COLUMN external_id text,
  ADD CONSTRAINT uq_services_external
    UNIQUE (external_source, external_id);
```

The same three-column addition applies to `locations`, `trainers`, `location_service_prices`, and `master_services`. `bookings` and `payments` are not imported — they are always created in our system — so they do not carry external IDs.

### Conventions

- `external_source` is a short stable label: `yclients`, `altegio_v3`, `legacy_csv`. It identifies the origin system, not an instance of one. Two gyms importing from YClients share a source label.
- `external_id` is the origin system's primary key, cast to text. Not our UUID, not a composite — whatever YClients calls it, that is what we store.
- Both columns are nullable. Entities created inside our system (a new service added through the admin API) have both columns `NULL`. `external_source IS NULL AND external_id IS NULL` is a valid state; `external_source IS NOT NULL AND external_id IS NULL` is an invalid state, rejected by a check constraint.

### Import pipeline

The import service is a standalone module (`sportlegion_booking.importers`) invoked by a Celery job or by a CLI, never by a user-facing HTTP call. Each importer is a subclass of `BaseImporter`:

```python
class BaseImporter:
    source: str                              # "yclients"
    entity_type: type[Base]                  # Service, Location, etc.

    async def fetch(self) -> Iterable[dict]: ...
    async def transform(self, row: dict) -> ImportRow: ...
    async def commit(self, batch: list[ImportRow]) -> ImportResult: ...
```

`commit` performs an upsert keyed on `(source, external_id)`:

```sql
INSERT INTO services (...)
VALUES (...)
ON CONFLICT (external_source, external_id) DO UPDATE
  SET title_i18n = EXCLUDED.title_i18n,
      duration_minutes = EXCLUDED.duration_minutes,
      ...,
      updated_at = now();
```

After the batch, a second pass marks rows that were not touched in this import as stale:

```sql
UPDATE services
   SET is_active = false,
       stale_since = now()
 WHERE external_source = :source
   AND external_id NOT IN (:current_ids)
   AND stale_since IS NULL;
```

Stale rows are not deleted, because bookings may still reference them. They are hidden from catalog queries and re-activated the next time the upstream row reappears.

### Traceability

Each import run writes one row to an `import_runs` table: `source`, `started_at`, `finished_at`, `rows_inserted`, `rows_updated`, `rows_marked_stale`, `errors`. Admin can answer "what changed in last night's import?" without looking at logs.

Each entity also exposes its origin in the API: `GET /v1/admin/services/{id}` returns `external_source` and `external_id` alongside the rest of the row.

### Tolerance for partial imports

An importer that fails halfway through does not leave the catalogue in an inconsistent state. Transforms are validated before any `commit` is called; a bad row fails the whole batch with a clear error and a diff, rather than inserting a partial result. The batch is re-runnable with the same input.

## Consequences

**Easier:**

- A gym joining the network imports its catalogue in one afternoon, not a week of reconciliation.
- "This service was renamed upstream" is one import run away; no manual SQL.
- Bulk edits can happen either at the source or in our admin UI. When the next import runs, any upstream change wins — but the admin UI also exposes a `managed_locally: true` flag on rows that should not be overwritten, and importers skip those.
- Debugging "why does this trainer have a weird price?" starts with `(external_source, external_id)` and a link to the upstream record.

**Harder:**

- Every catalog table carries two extra columns even for gyms that joined the network without an import. The cost is one small column per table per row; the benefit is no schema migration when the second gym arrives.
- The uniqueness constraint is per `(source, external_id)`, not per `external_id` alone. Two origins can reuse the same external id for different entities; this is intentional but easy to mis-model as "unique per external_id".
- The stale-marking pass depends on the importer knowing every currently-valid external id from the upstream. A partial fetch that returns only "changed since last run" cannot drive the staleness step on its own; the importer must distinguish delta-fetches from full-syncs and only run the staleness pass on the latter.

## Alternatives considered

### Match on business keys (name + location)

"If a service is called `Classic Workout` at Beverly Hills, it's the same service both runs." Works until upstream renames it. Then the next import creates a duplicate, and the operator has to merge by hand. Rejected because the entire point of an import pipeline is to survive upstream changes.

### Store the external id in a JSONB `metadata` column

Cheaper on the schema, but the uniqueness constraint has to become an expression index and the import code becomes JSON-path-heavy. For a field that is referenced on every import run, first-class columns are worth the cost.

### Ignore import, treat every gym join as a manual process

Defensible for the first gym. Painful for the second. The cost of designing for import now is low; the cost of retrofitting later, after the catalogue has thousands of rows, is high.
