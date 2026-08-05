# 0044. Admin panel: SQLAdmin MVP, custom web-admin for advanced flows

- **Status:** Proposed
- **Date:** 2026-04-21
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-21 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The SportLegion admin surface is not optional. Operating the system requires human interfaces for: locations, services, trainers, memberships, bookings (view + limited mutation), AI documents (upload, publish, rollback), few-shot examples ([ADR-0027](0027-few-shot-examples-as-versioned-files.md)), feature flags ([ADR-0034](0034-feature-flags-progressive-delivery.md)), audit log review ([ADR-0011](0011-interaction-log-vs-audit-log.md)), tool-invocation log, model-routing matrix edits ([ADR-0024](0024-multi-provider-chat-model-router.md)), SLO dashboard embed ([ADR-0032](0032-slo-and-error-budget-policy.md)), cost reconciliation reports ([ADR-0033](0033-cost-model-methodology.md)).

That's a lot. Building all of it at once risks over-investing in the surface before the underlying data model stabilises. Building none of it is not an option — the system cannot be seeded, tuned, or operated without admin access.

The architecturally honest answer is to split the problem. Plain CRUD on stable entities can be served by a generated admin panel with 1-2 weeks of work. Sophisticated workflows that need live LLM integration, multi-pane pivots, or embedded dashboards deserve a custom interface and are naturally authored in the separate `sportlegion_web` frontend repository mentioned in [ROADMAP §Beyond Phase 9](../ROADMAP.md).

## Decision

### Phase A — SQLAdmin for MVP

**Library**: `SQLAdmin` (`https://aminalaee.dev/sqladmin`). Python, FastAPI-native, SQLAlchemy-aware, auto-generates CRUD interfaces from models with minimal per-model configuration.

**Scope** (Phase A delivers these surfaces):

- **Full CRUD** for stable catalogue entities: `Location`, `Service`, `Trainer`, `TrainerService`, `FacilitySessionPrice`, `Membership`, `TimeOff`.
- **View + limited mutation** for transactional entities: `Booking` (view, status-only admin transitions via explicit actions), `Payment` (view only), `User` (view + soft-delete, no edit).
- **Read-only views** for audit-worthy content: `audit_logs`, `interactions` (with the redaction policy from [ADR-0012](0012-log-payload-sanitisation.md) already applied at write-time), `ai_documents` (metadata only — no chunk inspection from here), `ai_batches` ([ADR-0041](0041-openai-batch-api-for-offline-workflows.md)).
- **Admin actions** on entities:
  - `Booking`: mark `NO_SHOW`, force-cancel (with reason captured to audit log).
  - `User`: trigger GDPR export endpoint ([ADR-0021](0021-compliance-posture.md)), initiate soft-delete.
  - `AIDocument`: mark `is_published` / unpublish, trigger reindex.

**Mount path**: `/v1/admin/panel`. Served by the same FastAPI app as the public API, behind the same JWT middleware.

**RBAC**: existing `Membership` + role mechanism from [DESIGN §Core domain model](../DESIGN.md) and JWT claims from [ADR-0014](0014-auth-jwt-rotation.md).

| Role | SQLAdmin access |
| --- | --- |
| `CLIENT` | No access. 403. |
| `TRAINER` | View own schedule, own bookings, own `TrainerService` rows. No mutations. |
| `ADMIN` (scoped to a location) | Full CRUD for their location's catalogue (services, trainers, memberships, time-off), view bookings + audit log scoped to that location. |
| `SUPER_ADMIN` | Everything in Phase A scope. |

Location-scoping is enforced through SQLAdmin's filter/query hooks — every list-view query is augmented with the authenticated user's location memberships before execution.

**Audit**: every mutation action through SQLAdmin writes a row to `audit_logs` per [ADR-0011](0011-interaction-log-vs-audit-log.md) with `actor_user_id`, `actor_membership_id`, `action`, `entity_type`, `entity_id`, `before`, `after`, `ip_address`, `user_agent`, `trace_id`. Hook is a SQLAdmin `on_model_change` override.

**Timeline**: 1–2 weeks to functional MVP; 3–4 weeks to polished (custom form widgets for complex fields, bulk actions, saved filters).

### Phase B — Custom web-admin in `sportlegion_web`

When the user-facing web frontend materialises (per [ROADMAP §Beyond Phase 9](../ROADMAP.md)), a dedicated admin section is authored alongside it. The same codebase, the same auth, the same styling; separate route tree with role-gated access.

**Scope** (Phase B takes over from SQLAdmin for these flows):

- **Few-shot examples editor** ([ADR-0027](0027-few-shot-examples-as-versioned-files.md)) with **live preview** — edit an example, press "preview", the UI invokes the full RAG pipeline once against a test query using the proposed examples, shows the resulting answer alongside the current-production answer. This needs an interactive loop SQLAdmin cannot deliver.
- **Feature flag management** ([ADR-0034](0034-feature-flags-progressive-delivery.md)) — Unleash has its own UI but it's a separate login and doesn't integrate with our audit/RBAC. Re-expose flag management through our own UI so it joins the RBAC and audit story.
- **Model-routing matrix editor** ([ADR-0024](0024-multi-provider-chat-model-router.md)) — YAML validation, diff preview, dry-run against a test query, staged rollout via feature flag. This is exactly the workflow whose absence caused the example post-mortem ([docs/post-mortems/2026-02-example-openai-router-cascade.md](../post-mortems/2026-02-example-openai-router-cascade.md)).
- **Audit log pivot viewer** — a row in `audit_logs` has a `trace_id`; the viewer links directly to the matching Jaeger trace and Loki log stream. SQLAdmin cannot do this natively.
- **AI document ingestion status** with SSE subscription on `ai.document.indexed` events — admin uploads, watches progress live.
- **SLO / error-budget viewer** ([ADR-0032](0032-slo-and-error-budget-policy.md)) — either a Grafana embed or a native render of Prometheus queries, showing per-surface remaining budget.
- **Cost reconciliation viewer** ([ADR-0033](0033-cost-model-methodology.md)) — monthly reconciliation reports, estimate-vs-actual, drift flags.
- **Tool-invocation log** ([ADR-0026](0026-tool-calling-scope-and-injection-defense.md)) — filterable by tool, by outcome, by user; a debugging surface for AI behaviour.

### RBAC retained across phases

Both phases consume the same JWT + `Membership` + role mechanism. The role matrix expands in Phase B:

| Role | Phase A scope | Phase B additions |
| --- | --- | --- |
| `TRAINER` | Self-scope views | View own interaction log, own tool-call history |
| `ADMIN` (per location) | Location-scoped CRUD | Audit log with trace pivot for their location; feature-flag **view** only (no mutation) |
| `SUPER_ADMIN` | Everything | Feature-flag mutation, model-routing matrix editor, SLO / cost viewers, fine-tuning programme pages ([ADR-0040](0040-fine-tuning-strategy.md)) |

### Integration surfaces (both phases)

- **`DELETE /v1/me` cascade** ([ADR-0021](0021-compliance-posture.md)) — the admin panel sees soft-deleted users in a "recoverable" tab during the 30-day grace window, with a restore action (audit-logged).
- **Few-shot validation on write** — the admin API endpoint that SQLAdmin and the custom UI both call validates `output_json` against the Pydantic schema for the intent before accepting the write. Bad examples do not reach production (per [ADR-0027](0027-few-shot-examples-as-versioned-files.md)).
- **`is_published` on AI documents** requires explicit admin confirmation ([ADR-0029](0029-ai-security-posture.md) T10 defence — no auto-publish).

### What is explicitly not in the admin panel

- **Customer support workflows** — separate tool; support agents use the admin panel only for read-only user lookup.
- **Deep analytics and BI** — Metabase / Superset / Grafana consume the warehouse ([ADR-0035](0035-analytics-boundary-cdc.md)); not the admin panel's job.
- **Code deployment** — CI/CD owns this; the admin panel is about runtime data and configuration, not about shipping new code.
- **Secret management** — secrets live in SOPS + external secret manager per [ADR-0038](0038-secrets-rotation-policy.md); the admin panel never displays, accepts, or stores secret values. Configuration that references a secret displays only the secret's *name* (e.g., `secrets://stripe/beverly-hills`), never its value.

### Observability

- `admin_action_total{actor_role, entity_type, action}` — counter; every admin action emits this.
- `admin_session_total{role}` — counter on admin-panel sign-in.
- Every admin action produces a structured log entry with `trace_id`, feeding the audit log and the Jaeger pivot from Phase B.

## Consequences

**Easier:**

- Seeding the system and day-to-day operation become possible from week 2 rather than month 2.
- Catalogue entities get CRUD for free via SQLAdmin's generation; the team's attention focuses on the workflows SQLAdmin can't serve.
- The separation (SQLAdmin for stable, custom for interactive) matches the grain of the problem — generated CRUD for data shapes, custom UI for interactive workflows.
- RBAC and audit are uniform across both phases; a rebuild of the admin surface in Phase B doesn't reset the security model.

**Harder:**

- Two admin surfaces live concurrently through Phase B's rollout. Migration is incremental, with overlap; both must be kept functional until SQLAdmin is sunset per-surface.
- SQLAdmin is a dependency with its own release cadence; version bumps may occasionally require template adjustments.
- Audit-log hooks in SQLAdmin are a per-model override; easy to forget on a newly added model, which would leave a mutation unaudited. A lint rule / test enforces that every `ModelView` subclass overrides `on_model_change` / `on_model_delete` to call the audit writer.
- Phase B depends on the `sportlegion_web` frontend project existing, which is deferred per [ROADMAP](../ROADMAP.md). In the interim SQLAdmin carries advanced workflows as best it can, awkwardly.

## Alternatives considered

### Custom admin from day one

Full control, full cost. 4+ weeks to get feature-parity with what SQLAdmin delivers in 1-2. Means the system cannot be seeded or operated for a month. Rejected — bad ordering.

### FastAPI-Admin instead of SQLAdmin

Similar philosophy, less mature, smaller community. Both would work; SQLAdmin's documentation and examples are noticeably better at time of writing. A swap later (if FastAPI-Admin overtakes) is a template-level change.

### Django admin as a separate microservice

Django admin is unreasonably good at its job. Using it requires introducing Django to the stack — duplicate ORMs, duplicate auth, another framework to keep current. Two ORMs to keep in sync and two upgrade cadences to track outweigh the gain on a FastAPI + SQLAlchemy stack. Rejected for stack cohesion.

### Low-code admin builder (Retool, Appsmith, Budibase)

Fastest to working admin: 3-5 days to a usable panel. Trade: the admin lives in a third-party tool (or a self-hosted instance of one), so the privileged surface over production data sits outside our own auth, audit, and deploy pipeline. Integration with our audit log and RBAC is possible but awkward — each low-code tool re-invents those surfaces, and the re-invented version is the one that ends up authoritative for admin actions.

### Split MVP vs. advanced by entity instead of by flow shape

"CRUD in SQLAdmin, view-only in custom." Harder to draw the line; entities span both categories (a `Booking` row is read/written on different flows). The shape-of-flow split (data CRUD = SQLAdmin, interactive workflow = custom) matches the difference between what each tool does well.
