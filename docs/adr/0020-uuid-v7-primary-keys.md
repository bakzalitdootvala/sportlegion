# 0020. Primary keys: UUID v7 for entities, composite keys for junctions

- **Status:** Proposed
- **Date:** 2026-04-10
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-10 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Every new table needs a primary key. The options in a 2026 Postgres system are:

1. **Autoincrement `BIGSERIAL`**. Small, sortable, cheap to index. Publicly exposes sequence order: `/users/1`, `/users/2` tell an outsider how many users exist, let them enumerate ids, and leak growth rates.
2. **UUID v4**. Opaque, not enumerable, compatible across systems. Randomly distributed — every insert lands in a different page of a B-tree index, producing index fragmentation and page splits under sustained load. Measured 20-30% throughput loss on write-heavy tables.
3. **UUID v7 (RFC 9562)**. First 48 bits are a Unix-millisecond timestamp; remaining 80 bits are random. Monotonically increasing, so inserts go to the end of the index like a serial. Publicly indistinguishable from v4. Merged into the standard in 2024; first-class support in modern Postgres and in Python via `uuid-utils` or `uuid6`.

The choice affects every table. Getting it right now is cheap; changing it later is a schema migration with an application-wide search-and-replace.

For **junction tables** — `TrainerService`, `Membership`, `FacilitySessionPrice` — a synthetic id is an extra column that serves no purpose. The natural key is the combination of the foreign keys plus the role or scope; that combination is already unique and should be the primary key.

## Decision

### Entity tables use UUID v7

Every entity table — `users`, `bookings`, `payments`, `locations`, `trainers`, `services`, `time_off`, `refresh_tokens`, `oauth_identities`, `audit_logs`, `interactions`, `ai_documents` — has:

```python
from uuid import UUID
from uuid_utils import uuid7

class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid7,
    )
    ...
```

Postgres stores the value as `UUID`, indexes it as a B-tree. Insert order is monotonic at millisecond resolution, so the insert always lands at the right edge of the index. The leak of "how many users do you have?" stays contained — the timestamp embedded in a v7 UUID is the *creation time*, which is not sensitive, and the random tail makes enumeration impractical.

### Junction tables use composite primary keys

Junction tables have no synthetic id. The primary key is the set of foreign keys that naturally identifies the relationship:

| Table | Primary key |
| --- | --- |
| `master_services` | `(trainer_id, service_id)` |
| `membership` | `(user_id, location_id, role)` |
| `location_service_prices` | `(location_id, service_id)` |
| `oauth_identities` | `(provider, provider_sub)` |

The composite constraint makes duplicate relationship rows structurally impossible. A `Membership` with `(user_id=U, location_id=L, role=ADMIN)` cannot exist twice; there is no column for a duplicate to differ in.

For tables that need versioning (for example, `ai_documents`), the composite is `(doc_slug, version)`, which gives idempotent re-upload for free: a second upload of version 3 is the same row.

### Exposed format

UUIDs serialise as canonical 8-4-4-4-12 hex strings in JSON. A client cannot tell v4 from v7 by inspection; they are both valid UUIDs. A URL path segment is the same shape regardless.

### Migration path from placeholder ids

During scaffolding, some tables started with `BIGSERIAL` placeholders. Converting them to UUID v7 is:

1. Add `id_new UUID` column with `default = uuid7()`.
2. Backfill for existing rows (trivial for an empty scaffolding table; requires a backfill script on populated ones).
3. Drop the old `id`, rename `id_new` to `id`, re-point foreign keys.

This is a textbook expand-contract migration (see ADR-0007) and is safe to run without downtime.

## Consequences

**Easier:**

- Public-facing ids are not enumerable. Scraping `/v1/users/1`, `/v1/users/2`, ... does not work; the attacker has to know a specific id.
- Insert performance matches `BIGSERIAL`: no random-insert fragmentation, clean page fills, predictable growth.
- Cross-environment stability: the same entity inserted in dev and re-inserted in prod has different ids, which is what we want. IDs are never compared across environments.
- Junction tables have no phantom columns. A `TrainerService` row is exactly what it looks like: the pair of foreign keys, plus the optional override fields.

**Harder:**

- The project depends on `uuid-utils` (or an equivalent) until Python stdlib adds `uuid.uuid7()` — a change that is planned but not shipped at the time of writing. The dependency is single-purpose and widely used; the risk is acceptable.
- UUID v7 embeds creation time at millisecond resolution. This is not a secret, but someone aware of the format can extract "when was this user created?" from the id. Where that matters (for example, sensitive booking ids), the ADR is the place to record the consideration; in practice, the insert timestamp is already available in the `created_at` column.
- Junction tables cannot be referenced by id in APIs, because there is no single id. They are referenced by the composite. Our API never exposes junction ids directly; it always works through the owning entities (a user's `Membership` is reached via `GET /v1/me/memberships`, not via `GET /v1/memberships/{id}`).

## Alternatives considered

### `BIGSERIAL` everywhere

Smaller columns (8 bytes vs 16), simpler to type in a URL, standard since the dawn of time. The enumeration leak is the killer. Once you have shipped a `BIGSERIAL` on a public endpoint, you cannot retract it without breaking all existing clients.

### UUID v4 everywhere

The default recommendation for the last decade. Opaque, safe, portable. The write-side cost is not zero. A bookings table inserting at sustained rate under a random-ordered UUID is measurably slower than the same table under a monotonic UUID. v7 is the better default for systems that write fast.

### Snowflake / ULID / KSUID

All are monotonic-UUID-adjacent schemes that predate v7. Each has its own library support and its own format. We prefer v7 because it is a standard, because every language library handles it as a UUID, and because the ecosystem is converging on it.

### Mixed: `BIGSERIAL` for internal tables, UUID for exposed ones

Reasonable, and what many legacy systems converge on. Produces two id styles in the codebase, with the ever-present risk that someone exposes an internal table and leaks the serial. The uniformity of UUID v7 everywhere is cheap enough to prefer.
