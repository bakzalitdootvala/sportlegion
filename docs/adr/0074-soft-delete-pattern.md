# 0074. Soft-delete pattern across the domain

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Several entities in the SportLegion domain need a "deleted" state that is not equivalent to "physically gone from the database":

- **Users** — when a user closes their account, foreign-key references from bookings, payments, audit-logs must remain intact. The user record is no longer "alive" but cannot be removed without breaking history.
- **Bookings** — cancelled bookings are not deleted; they have a `CANCELLED` status. Soft-delete applies to a different concern: "this booking record was created in error and should be hidden from all UI and reports".
- **Services / trainers / locations** — operators can deprecate offerings without losing the historical record of bookings against them.
- **Payments** — payment records are append-only by financial regulation; "delete" must mean "no longer visible" rather than "gone".
- **Audit logs** — never deleted at all (even soft); retention managed by archival policy.

The naive approach — `DELETE FROM users WHERE id = ?` — is wrong for two reasons. First, it cascades: foreign-key constraints either reject the delete or null out references, and either is a corruption of historical truth. Second, it is irreversible — a user who reactivates within the policy window cannot be restored cleanly.

A soft-delete column makes this reversible and preserves history. The pattern is well-known but has subtle pitfalls:

- **Forgotten filter.** Every `SELECT` must include `WHERE deleted_at IS NULL` to exclude soft-deleted rows. Forgetting it leaks deleted entities into results — a privacy issue under GDPR (article 17, "right to erasure").
- **Uniqueness violations.** `UNIQUE (email)` rejects re-registration with the same email if a soft-deleted row holds it. Partial indexes solve this.
- **Cascade ambiguity.** When a parent is soft-deleted, are children also soft-deleted? Depends on the domain — bookings under a soft-deleted user are usually still visible to admins, but child wearable-account-tokens definitely are revoked.
- **Soft-delete vs GDPR-erasure.** A user invoking right-to-erasure is *not* the same as soft-delete. GDPR requires actual erasure or anonymisation, typically within 30 days. Soft-delete is a UX pattern for routine "I closed my account"; GDPR-erasure is a legal pattern for "delete my data forever".

The decision needs to specify which entities use soft-delete, the column conventions, the uniqueness handling, the cascade rules, and the boundary between soft-delete and GDPR-erasure.

## Decision

### Soft-delete-eligible entities

Soft-delete is applied to entities where:
- The record participates in foreign-key relationships that need to remain referentially intact
- Re-creation by the same business identifier (e.g. same email) is plausible
- Restoration within a policy window is a documented user-facing flow

| Service | Entity | Soft-delete? | Rationale |
|---|---|---|---|
| booking | `users` | yes | FK targets in bookings/payments/audit; restoration possible |
| booking | `external_identities` | yes | FK target in users; revocation reversible |
| booking | `services` | yes | FK target in bookings; deprecation is reversible |
| booking | `trainers` | yes | FK target in bookings/sessions |
| booking | `locations` | yes | FK target in services/trainers/sessions |
| booking | `bookings` | no | Status state machine is the source of truth (`CANCELLED`); soft-delete only for "created in error" admin-fix scenarios — *very* rare |
| booking | `audit_logs` | no | Append-only by [ADR-0011](0011-interaction-log-vs-audit-log.md) |
| booking | `time_off` | yes | FK target in trainers; trainers may un-cancel time off |
| payments | `payment_intents` | no | Append-only by financial-regulation policy; status state machine handles cancelled/refunded |
| payments | `subscriptions` | no | Status state machine handles cancellation; webhook reconciliation needs the row |
| notifications | `templates` | yes | Operator may deprecate and restore templates |
| notifications | `deliveries` | no | Append-only delivery log |
| notifications | `opt_outs` | no | Append-only — opt-out is itself a permanent record |
| search | `search_logs` | no | Append-only |
| ai (Qdrant) | corpus chunks | no | Hard delete on ingestion changes; vector store has its own lifecycle |
| ai (Postgres) | `ai_drafts` | no | Append-only review queue per [ADR-0053](0053-ai-integration-patterns.md) |

### Column convention

Every soft-delete-eligible table has:

- `deleted_at TIMESTAMPTZ NULL` — null when alive, set to `NOW()` when soft-deleted
- `deleted_reason TEXT NULL` (optional, table-by-table) — short code like `'user_initiated'`, `'admin_action'`, `'merge_duplicate'`
- `deleted_by UUID NULL` — actor who performed the soft-delete (FK to `users.id` for user/admin actions, NULL for system-initiated)

### Filter convention

ORM models declare a base query class that *includes* `WHERE deleted_at IS NULL` by default. Explicit "show including deleted" queries opt out via a method like `.including_deleted()`. Raw-SQL access (rare; allowed only for operational tooling) must add the filter manually — code review and lint rules enforce this.

### Uniqueness handling

For columns that need uniqueness across alive rows, partial indexes are used:

```
CREATE UNIQUE INDEX users_email_unique_alive
  ON users (tenant_id, lower(email))
  WHERE deleted_at IS NULL;
```

This permits re-registration with the same email after a previous soft-delete (the new user gets a fresh row), while preventing duplicates among alive users. The lower-cased email handles case-insensitive equality without functional indexes on the production column.

### Cascade rules

Cascade is *not* automatic via DB-level `ON DELETE`. Soft-deletes do not propagate to FK children at the database layer; that is application logic. Each parent's soft-delete handler explicitly decides per child:

- **User soft-deleted** → wearable accounts revoked at provider, tokens encrypted-and-archived, sessions invalidated. External identities soft-deleted. Bookings *kept* visible to admins for historical/financial integrity. Audit-log rows untouched.
- **Service soft-deleted** → existing bookings unchanged. Future availability hides the service. Search indexes refresh to exclude.
- **Trainer soft-deleted** → existing bookings reassigned per cancellation policy, or kept with the soft-deleted trainer for history (admin choice). Future bookings disallowed.
- **Location soft-deleted** → all locations are managed-by-operator; this is a heavy operation. Triggers a tenant-scoped admin notification and is gated by a confirmation step. Existing bookings remain; future bookings refuse.

### Soft-delete vs GDPR-erasure

These are **different operations**:

| Aspect | Soft-delete | GDPR-erasure |
|---|---|---|
| Trigger | User closes account, admin deprecates entity | User invokes right-to-erasure (article 17) |
| Effect | `deleted_at = NOW()` | Anonymisation or physical deletion of PII columns |
| Reversible | Yes, within policy window (90 days default) | No |
| Audit log | Records the soft-delete | Records the erasure with the data anonymised |
| Compliance scope | UX feature | Legal requirement |
| Retention | Policy-driven, default 90 days then archived | Within 30 days of request per GDPR |

GDPR-erasure flow per [ADR-0021](0021-compliance-posture.md):

1. User requests via `DELETE /v1/me` or admin endpoint
2. Soft-delete is performed immediately (`deleted_at = NOW()`) — user no longer sees their account
3. A scheduled erasure job runs: at 30 days post-soft-delete (configurable per legal requirement), the row is anonymised — PII fields (email, phone, name, photo references, free-text notes) are replaced with `'deleted_user_<UUID>'` placeholder; non-PII fields remain for referential integrity
4. The anonymisation is recorded in `audit_logs` with the original PII *not* logged (per [ADR-0012](0012-log-payload-sanitisation.md))
5. Audit-log rows referencing the user retain the user_id; PII inside those audit rows is also scrubbed by the same job

Within the 30-day window the user can reactivate their account; after the window, they cannot.

For wearables tokens (per [ADR-0064](0064-wearables-integration.md)), the GDPR-erasure flow additionally revokes tokens at the provider within the 60s SLA mandated by ADR-0064 — independent of the 30-day anonymisation timer.

### Restoration

A `POST /v1/admin/users/{id}/restore` endpoint sets `deleted_at = NULL`, audit-logs the action, and re-issues credentials if needed. Restoration is allowed only within the policy window (default 90 days) and only by an admin role (`platform_admin` or tenant-scoped `tenant_admin` per [ADR-0073](0073-multi-tenancy-organization.md) tenancy model).

Restoration of GDPR-anonymised users is impossible — the data is gone.

## Consequences

**Easier:**

- **Foreign-key integrity preserved.** Historical bookings against deleted users / services / trainers continue to render correctly with their original references.
- **Reversible UX flows.** "I accidentally deleted my account, can I get it back?" is a one-line admin operation, not a database recovery.
- **Auditability.** Every soft-delete is recorded with actor, reason, timestamp — easier than reconstructing from binary log when something needs investigation.
- **Compliance-aware.** Clear separation between routine soft-delete and GDPR-erasure means legal-team handovers are simple — "show me what happens to a deleted user" has a clear answer.

**Harder:**

- **Forgotten filter is now a privacy bug.** Any `SELECT` that misses `WHERE deleted_at IS NULL` leaks soft-deleted rows. Mitigated by ORM defaults, lint rules in CI, and Row-Level Security (per [ADR-0075](0075-row-level-security.md), which can layer on a `deleted_at IS NULL` policy as defence-in-depth — though the primary RLS use is tenant isolation).
- **Partial indexes need extra care during migration.** Renaming or restructuring a unique constraint requires recreating the partial index conditional on `deleted_at IS NULL` — easy to miss in expand-contract migrations.
- **Cascade-decision fatigue.** Every parent-child relationship needs an explicit "what happens to the children" decision. Captured per-table in DESIGN.md; reviewed during code review.
- **Two-stage delete logic.** `DELETE` button in admin UI does soft-delete; periodic job does anonymisation. Two code paths to keep correct.
- **Tests must cover both states.** Each entity needs tests for "is alive", "is soft-deleted but visible to admin", "is anonymised". Triple test surface.
- **Reporting must be soft-delete-aware.** Warehouse star schema (per [ADR-0083](0083-warehouse-star-schema-scd2.md)) decides per-fact-table whether to include soft-deleted rows. Default: include all, with `is_deleted` and `deleted_at` as columns in fact tables; dashboards filter as needed.

## Alternatives considered

### Hard-delete with cascade

Use `ON DELETE CASCADE` on FKs. When a user is deleted, all their bookings, payments, audit rows are deleted too. Decision rejected because:

- Destroys historical truth — financial reports cannot answer "how much revenue did this user generate" because the rows are gone
- Cannot reverse — a user who deletes by accident has no recourse
- Audit-trail gap — investigations into past behaviour become impossible

### Hard-delete with archive table

Move deleted rows to an `archive_users` table, hard-delete from `users`. Symmetric to soft-delete in capability but uses two tables. Decision rejected because:

- All FKs from bookings to users break — they have to be re-pointed at `archive_users` or some unified view
- Archive tables drift in schema from live tables over time
- Reads that span "alive + archived" become UNION ALL queries — performance and correctness footguns

Single-table soft-delete is operationally simpler.

### Versioned-row approach

Instead of soft-delete, every change creates a new row with a version number; "delete" is "create a new version with `is_deleted = true`". Decision rejected because:

- Massive data inflation for entities that change frequently
- Query complexity (every read needs `WHERE version = (SELECT MAX(version) FROM ... WHERE id = ...)`)
- Better tools exist for "I need full history of changes" — audit-log + warehouse SCD-2 (per [ADR-0083](0083-warehouse-star-schema-scd2.md))

Soft-delete is a *current-state* concern; versioning is a *historical-state* concern. Conflating them produces a query model that is bad at both.

### Soft-delete only on root entities, no children

Soft-delete `users` but not `external_identities`, `wearable_accounts`, etc. Cascade by hard-delete or no-op. Decision rejected because:

- External identities and wearable accounts are themselves user-facing concepts that need their own audit trail
- Hard-deleting children defeats the purpose of soft-delete on the parent
- The volume cost is negligible

Apply soft-delete consistently across the immediate user-facing graph.
