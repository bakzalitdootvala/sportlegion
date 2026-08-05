# AGENTS.md — Guide for AI coding agents working on SportLegion

This file is the synthesised instruction set for any AI coding agent (Cursor, Claude Code, Codex, Aider, and others) operating inside this repository. Human contributors read [CONTRIBUTING.md](CONTRIBUTING.md); AI agents read this first.

The rules below are not suggestions. Violations either break the build, break the architecture, or silently degrade security. When in doubt, follow the most conservative rule.

## Project in one paragraph

**SportLegion** is a multi-location sport-facility booking platform built as nine cooperating Python services: `sportlegion_booking` (FastAPI REST API, transactional core), `sportlegion_bot` (aiogram-based, multi-messenger), `sportlegion_ai` (LangChain + LangGraph RAG assistant), `sportlegion_payments`, `sportlegion_notifications`, `sportlegion_search`, `sportlegion_realtime`, `sportlegion_warehouse`, and `sportlegion_marketing`. The decomposition is [ADR-0071](docs/adr/0071-service-decomposition-nine-services.md), amended for the ninth service by [ADR-0107](docs/adr/0107-marketing-service-bounded-context.md). It targets a three-host, three-continent active-active deployment with Postgres HA via Patroni, Cloudflare LB with geo-steering, and a multi-provider LLM stack (OpenAI / Anthropic / Google / DeepSeek / xAI) selected by a per-request router. The project is at **architecture-first** stage: design is near-complete (118 ADRs and rising), runtime code lands in phases per [docs/ROADMAP.md](docs/ROADMAP.md).

## Build, test, lint, run

Every command goes through the [Makefile](Makefile). Do not invent ad-hoc invocations.

| Task | Command |
| --- | --- |
| Install dependencies | `make install` |
| Start local stack | `make up` |
| Run all tests | `make test` |
| Run only unit tests | `make test-unit` |
| Run integration tests (testcontainers) | `make test-integration` |
| Lint | `make lint` |
| Format | `make fmt` |
| Typecheck (strict mypy) | `make typecheck` |
| Pre-commit quick check | `make check` |
| Apply migrations | `make migrate` |
| Security scan | `make security-scan` |
| Full help | `make help` |

If a target prints "TODO (ROADMAP Phase N)" and exits 1, the implementation has not yet landed. Do not improvise an alternative — open an issue referencing the relevant phase.

Dependency tooling is **`uv`** exclusively. Never use `pip install`, `poetry`, `pipenv`, `conda`, or any other Python package manager within this repo. See [CONTRIBUTING.md §Tooling policy](CONTRIBUTING.md).

## Architecture at a glance

Start with [docs/adr/README.md](docs/adr/README.md) — the index of 118 ADRs organised by status. Essential reads, in order:

- [ADR-0001](docs/adr/0001-record-architecture-decisions.md) — the ADR process itself.
- [ADR-0002](docs/adr/0002-service-boundaries.md) — service boundaries and HTTP-only interservice communication.
- [ADR-0016](docs/adr/0016-rag-as-langgraph-stategraph.md) — RAG pipeline shape.
- [ADR-0028](docs/adr/0028-multi-agent-role-decomposition.md) — three-agent decomposition (Retrieval / Synthesis / Safety).
- [ADR-0031](docs/adr/0031-active-active-application-deployment.md) — deployment topology.
- [ADR-0052](docs/adr/0052-ai-skills-above-tools.md) + [ADR-0053](docs/adr/0053-ai-integration-patterns.md) — AI skills layer and the four integration directions (inbound / outbound / write-back / human-in-loop).
- [ADR-0055](docs/adr/0055-no-crewai-no-autogen.md) — what we deliberately do not adopt and why (orchestration framework choice).
- [ADR-0057](docs/adr/0057-multi-messenger-ingress.md) + [ADR-0059](docs/adr/0059-omnichannel-messenger-gateway.md) — multi-messenger ingress (native adapters) and the Twilio escape hatch.
- [ADR-0061](docs/adr/0061-sport-catalog.md) — sport vocabulary (Olympic + region-popular + cross-cutting fitness modalities) with `medical_attention_tier` driving Safety routing.
- [ADR-0062](docs/adr/0062-session-formats.md) — session formats (group / mini-group / personal / pair / self-led) + 1h default duration.
- [ADR-0063](docs/adr/0063-visit-and-membership-pricing.md) + [ADR-0068](docs/adr/0068-subscription-billing.md) — visit modes and Stripe Subscriptions wiring (drop-in + monthly + yearly).
- [ADR-0064](docs/adr/0064-wearables-integration.md) — Strava / Garmin / WHOOP / Polar integration; biometric privacy boundaries.
- [ADR-0065](docs/adr/0065-workout-programming-model.md) — exercise library, program templates, sets/reps/RPE/tempo session logging.
- [ADR-0066](docs/adr/0066-class-capacity-waitlist-skill-levels.md) — group-class capacity, waitlist with 30-min promotion TTL, skill-level gating.
- [ADR-0067](docs/adr/0067-equipment-and-resource-booking.md) — courts, lanes, racks, machines (self-led resource booking distinct from class booking).
- [ADR-0069](docs/adr/0069-human-in-the-loop-interrupt-pattern.md) — human-in-the-loop subsystem: LangGraph `interrupt()` + tiered review queue (P0/P1/P2) + specialist reviewer pools + reviewer feedback flywheel.
- [ADR-0070](docs/adr/0070-inter-service-contracts-openapi.md) — what we deliberately do not adopt for inter-service contracts (gRPC / GraphQL / tRPC / ConnectRPC) and why; REST + OpenAPI 3.1 is the single contract format. Schema-first pipeline lives in [ADR-0036](docs/adr/0036-api-versioning-and-deprecation.md) §amendment.

The status convention is **important**: `Proposed` means the decision exists on paper; `Accepted` means it is in force for the current state of the repository. Do not treat Proposed ADRs as facts — they are intent.

## Hard rules (absolutely never)

These are non-negotiable. Violations fail review even if the code works.

1. **Never put a SQLAlchemy ORM model in an API response.** Always go through a Response DTO ([ADR-0046](docs/adr/0046-dto-layering-and-mapping.md)).
2. **Never expose a write/destructive tool to the LLM.** Tools are read-only. Cancellation, rescheduling, price changes, document publishing flow through user-driven UI only ([ADR-0026](docs/adr/0026-tool-calling-scope-and-injection-defense.md)).
3. **Never inject a secret value into a prompt or a log.** Secrets are referenced by name (`secrets://...`). Log-sanitisation runs, but do not rely on it — don't put them there in the first place ([ADR-0012](docs/adr/0012-log-payload-sanitisation.md), [ADR-0038](docs/adr/0038-secrets-rotation-policy.md)).
4. **Never pickle untrusted input.** Use JSON + Pydantic. `yaml.safe_load` never `yaml.load` ([ADR-0039](docs/adr/0039-web-security-posture.md) W6).
5. **Never take `user_id` / `location_id` from a tool-call argument.** Identity comes from the authenticated session, injected by the dispatcher ([ADR-0026](docs/adr/0026-tool-calling-scope-and-injection-defense.md)).
6. **Never concatenate user input into a prompt string.** Parameterised `ChatPromptTemplate` only ([ADR-0016](docs/adr/0016-rag-as-langgraph-stategraph.md), [ADR-0029](docs/adr/0029-ai-security-posture.md) T1).
7. **Never call `logger.*` with raw secrets or raw user payloads.** Use structured logging with `structlog`; rely on the sanitiser processor ([ADR-0012](docs/adr/0012-log-payload-sanitisation.md)).
8. **Never write to `master` or `dev` directly.** Branch + PR + review, always.
9. **Never skip hooks with `--no-verify`, `--no-gpg-sign`, or similar.** If a hook fails, fix the root cause.
10. **Never introduce PII into fine-tuning training sets without the sanitiser pipeline** ([ADR-0040](docs/adr/0040-fine-tuning-strategy.md)). A trained model is irrecoverable if PII leaks in.
11. **Never share DTOs across services.** Each of `sportlegion_booking`, `sportlegion_bot`, `sportlegion_ai` owns its own ([ADR-0002](docs/adr/0002-service-boundaries.md), [ADR-0046](docs/adr/0046-dto-layering-and-mapping.md)).
12. **Never use `git add -A` or `git add .` blindly.** Add specific files; `.env`, credentials, large binaries must never be committed.
13. **Never reference a floating model alias** (`gpt-5`, `gpt-5.6`, `gemini-3.6-flash`, `deepseek-v4-flash`) in code, config, or prompts. Always a pinned snapshot via the model registry ([ADR-0049](docs/adr/0049-ai-model-version-pinning.md)) — `gpt-5.6-sol-2026-07-09`, `claude-haiku-4-5-20251001`, `gemini-3.6-flash-001`, `deepseek-v4-flash-20260424`, etc.
14. **Never edit a prompt file without bumping its version and updating its `CHANGELOG.md`.** Prompts are versioned artefacts; the eval gate must re-run ([ADR-0048](docs/adr/0048-prompt-versioning-and-lifecycle.md)).
15. **Never write to another service's database from AI code.** Writes from `sportlegion_ai` go through the `ai_drafts` review queue or observation events — never direct SQL, never sync write calls ([ADR-0053](docs/adr/0053-ai-integration-patterns.md)).
16. **Never introduce CrewAI, AutoGen, OpenAI Swarm, or any other multi-agent orchestration framework.** LangGraph remains the sole orchestrator; supplements are not accepted ([ADR-0055](docs/adr/0055-no-crewai-no-autogen.md)). Re-evaluation requires an ADR amendment, not a PR.
17. **Never put PII through Qdrant.** Qdrant is the RAG corpus. Booking, user, payment, and audit data go through Postgres, and search over them through ElasticSearch ([ADR-0092](docs/adr/0092-search-engine-elasticsearch-primary.md)) — never the vector store.
18. **Never bypass adapter messaging-window rules.** Each messenger platform has session/template/quota rules enforced in its adapter ([ADR-0057](docs/adr/0057-multi-messenger-ingress.md)). Handlers must respect `ConversationReply.deliverability` and never construct platform-native message payloads directly.
19. **Never auto-merge accounts on email collision across OAuth providers.** Linking requires an active session of the original account ([ADR-0058](docs/adr/0058-oauth-identity-providers.md)). Hostile-takeover defence.
20. **Never use free-text for sport names.** Catalog is controlled vocabulary ([ADR-0061](docs/adr/0061-sport-catalog.md)); add-a-sport requires PR + locale translations + family/intensity/medical-attention-tier assignment.
21. **Never pull GPS polylines or medical-grade ECG data from wearables.** Activity summaries only ([ADR-0064](docs/adr/0064-wearables-integration.md)). Privacy escalation ladder cleared by deferring polylines indefinitely.
22. **Never let AI auto-promote from waitlist or auto-confirm a class booking.** Waitlist promotion requires explicit user confirmation within the 30-minute TTL ([ADR-0066](docs/adr/0066-class-capacity-waitlist-skill-levels.md)). Same write-discipline as ADR-0026.
23. **Never bypass atomic capacity / visit counters.** The race-safe `UPDATE ... SET counter = counter + 1 WHERE counter < cap RETURNING *` patterns ([ADR-0063](docs/adr/0063-visit-and-membership-pricing.md), [ADR-0066](docs/adr/0066-class-capacity-waitlist-skill-levels.md)) are not optional shortcuts.
24. **Never silently fall through to drop-in pricing when a membership should cover a booking and the subscription provider is down.** Tell the user "billing temporarily unavailable" — never double-charge silently ([ADR-0068](docs/adr/0068-subscription-billing.md)).
25. **Never skip trainer verification for Tier-3 sport skill upgrades.** Combat sports / Olympic weightlifting / equestrian / plyometrics-heavy programs require trainer-verified `advanced` / `elite` skill — self-report is insufficient ([ADR-0061](docs/adr/0061-sport-catalog.md), [ADR-0066](docs/adr/0066-class-capacity-waitlist-skill-levels.md)).
26. **Never bypass the HITL `interrupt()` flow on P0 review kinds.** Tier-3 sport contraindications, clinical-clearance queries, and payment disputes >€100 must route through LangGraph `interrupt()` with the appropriate `review_kind` and reviewer pool ([ADR-0069](docs/adr/0069-human-in-the-loop-interrupt-pattern.md)). Do not auto-resolve, do not silently fall through to canned response. Pool empty at P0 → escalate to ops director, never auto-approve.
27. **Never write reviewer-flywheel data without the opt-in flag.** `feeds_few_shot` and `feeds_eval_set` columns on `review_queue` and `ai_drafts` are reviewer-set, not auto-set. Auto-promoting every approved review into the few-shot library pollutes gold-standard curation ([ADR-0069](docs/adr/0069-human-in-the-loop-interrupt-pattern.md), [ADR-0027](docs/adr/0027-few-shot-examples-as-versioned-files.md)).
28. **Never introduce gRPC, GraphQL, tRPC, or ConnectRPC for inter-service contracts.** REST + OpenAPI 3.1 + JSON is the single contract format ([ADR-0070](docs/adr/0070-inter-service-contracts-openapi.md)). Re-evaluation requires an ADR amendment with one of the named triggers fired (non-Python service / sustained internal RPS > 5k for 30 days / bidirectional streaming requirement / GraphQL-justified web-frontend aggregation surface / Python ConnectRPC at stable-1.0). Don't sprinkle "high-frequency path uses gRPC" without that trigger.
29. **Never hand-write inter-service client DTOs.** Bot and AI consume booking's API via codegen from the published OpenAPI 3.1 spec ([ADR-0036](docs/adr/0036-api-versioning-and-deprecation.md) §Schema-first pipeline). The committed `_generated.py` files are exclusively bot-edited; manual edits trigger CI failure.
30. **Never break the API contract without bumping the version.** `oasdiff` runs in CI on every PR; introducing a breaking change (per the classification in [ADR-0036](docs/adr/0036-api-versioning-and-deprecation.md)) without a `v1 → v2` URL-path bump fails CI. Override requires `# api-break-acknowledged: <reason>` waiver comment + reviewer approval.

## Strong conventions (break only with a reason, and write down the reason)

- **Python 3.12**, strict mypy, ruff with the rule set in [pyproject.toml](pyproject.toml). No `# type: ignore` without an adjacent comment explaining why.
- **Tests are part of the change**, not a follow-up PR. Integration tests use `testcontainers` (real Postgres + real Redis), not mocks.
- **Bilingual documentation** — [README.md](README.md) / [README.ru.md](README.ru.md) and similar paired files. Heading counts match between language versions (CI verifies). Engineering artefacts — code, commits, OpenAPI, ADR bodies — are **English-only** per [CONTRIBUTING.md §Documentation languages](CONTRIBUTING.md).
- **Commit messages follow Conventional Commits**: `feat(scope): ...`, `fix(scope): ...`, `chore`, `docs`, `test`, `refactor`, `perf`, `ci`, `build`, `revert`.
- **External calls have explicit timeouts.** No library defaults on `httpx`, no unbounded `async.wait_for`.
- **Auxiliary systems fail open** ([ADR-0006](docs/adr/0006-fail-open-for-auxiliary-systems.md)): Redis cache, rate limiter, interaction log, OpenAI, Qdrant. Log a fallback event and increment a counter.
- **Structured output is the default for non-user-facing LLM calls** ([ADR-0025](docs/adr/0025-structured-output-default.md)). `with_structured_output(PydanticModel)`, `strict: true`.
- **Feature flags gate risky rollouts** ([ADR-0034](docs/adr/0034-feature-flags-progressive-delivery.md)). New payment integrations, model-routing changes, expand-contract migrations.
- **Migrations are idempotent and expand-contract** ([ADR-0007](docs/adr/0007-migration-safety-policy.md)). PR description names the lock class of each DDL operation.
- **Every non-trivial design choice gets an ADR** — not a decision buried in a PR description.

## Adding things correctly

### New ADR

1. Copy the most recent `docs/adr/NNNN-*.md` as a template.
2. Increment the number. Filename is `NNNN-kebab-case-title.md`.
3. Fill Context / Decision / Consequences / Alternatives considered.
4. Set status `Proposed` (unless it describes a process that is in force the moment it is written — then `Accepted`).
5. Update **both** [docs/adr/README.md](docs/adr/README.md) (EN table) and [docs/adr/README.ru.md](docs/adr/README.ru.md) (RU summaries) in the same PR.

### New tool for the AI (LangChain `bind_tools`)

1. Confirm it is read-only. If it mutates state, stop — route through UI instead ([ADR-0026](docs/adr/0026-tool-calling-scope-and-injection-defense.md)).
2. Pydantic input schema; `user_id` / `location_id` are injected, not declared.
3. Result bounded to 4 KB; free-form text fields pass through moderation.
4. Wire up `interactions` log write + OpenTelemetry span.
5. Add to the whitelist in `ops/config/ai_tools.yaml`.

### New AI skill ([ADR-0052](docs/adr/0052-ai-skills-above-tools.md))

1. Create `sportlegion_ai/skills/{snake_case_name}/` with `skill.py`, `schemas.py` (SkillInput/SkillOutput), `tests/`.
2. Declare `required_tools` (subset of the ADR-0026 registry) and `required_prompts` (name + version from [ADR-0048](docs/adr/0048-prompt-versioning-and-lifecycle.md)).
3. Add an eval set under `sportlegion_ai/eval/skills/{name}/` — at least 20 labelled cases at launch.
4. Skills never write directly. Write-path is through `ai_drafts` or observation events ([ADR-0053](docs/adr/0053-ai-integration-patterns.md)).
5. Register the skill in the `intent_router` → `skill_name` mapping.

### New prompt or prompt version ([ADR-0048](docs/adr/0048-prompt-versioning-and-lifecycle.md))

1. Add/edit under `sportlegion_ai/prompts/`. Directory layout: `agents/`, `nodes/`, `templates/`.
2. YAML frontmatter mandatory (`name`, `version`, `target_model`, `output_schema`, `linked_adrs`, `vars`).
3. Bump `version` semver-style. Clear `last_eval_date` — CI bot fills it on pass.
4. Add a `CHANGELOG.md` entry in the same directory (reason, expected effect, eval delta).
5. Rollback is a file-move into `archive/`; keep at most one non-archived file per prompt directory.

### New model in the routing matrix ([ADR-0049](docs/adr/0049-ai-model-version-pinning.md))

1. Add an entry to `sportlegion_ai/models.yaml` with a pinned snapshot (dated suffix mandatory).
2. Include `pricing`, `capabilities`, `context_window`, `deprecation_date` (null allowed).
3. Run the eval harness against every prompt that routes to the new logical name.
4. Roll out behind a feature flag ([ADR-0034](docs/adr/0034-feature-flags-progressive-delivery.md)); keep the previous snapshot for 30 days, then prune.

### New messenger platform ([ADR-0057](docs/adr/0057-multi-messenger-ingress.md))

1. Decide native vs. Twilio gateway via the rubric in [ADR-0059](docs/adr/0059-omnichannel-messenger-gateway.md): dominant in operating geography + rich UX worth preserving + one-time onboarding → native; otherwise → Twilio sub-channel.
2. For native: implement `MessengerAdapter` Protocol under `sportlegion_bot/adapters/{platform}/`. Webhook URL `/v1/hooks/{platform}`; Cloudflare WAF rule for the platform's CIDR; secret rotation per [ADR-0038](docs/adr/0038-secrets-rotation-policy.md).
3. Adapter enforces platform-specific messaging windows (Messenger 24h, WhatsApp Business templates, iMessage user-initiated). Handlers see `ConversationReply.deliverability` only.
4. Add identity row pattern in `external_identities` with `provider_kind="messenger"`.
5. Use the unified `processed_events` table for idempotency, FSM on shared Redis namespaced `bot:fsm:{platform_id}:...`.

### New OAuth identity provider ([ADR-0058](docs/adr/0058-oauth-identity-providers.md))

1. Add an entry under `ops/config/oauth_providers.yaml`. Reference secrets via `secrets://...`.
2. Implement adapter in `sportlegion_booking/auth/oauth/{provider}.py` per the provider's protocol (OIDC / OAuth 2.0 / Telegram Login HMAC).
3. Identity row uses `external_identities` with `provider_kind="oauth"`.
4. Email-collision policy: never auto-merge across providers; require active session on link flow.
5. Step-up auth path documented for the provider (re-auth flow for sensitive operations).

### New AI skill enrolling debate ([ADR-0054](docs/adr/0054-multi-agent-debate.md))

1. Author the skill per [ADR-0052](docs/adr/0052-ai-skills-above-tools.md) standards first; debate is a sub-feature of the skill.
2. Open a separate ADR amendment (not a freeform PR) supplying: domain rationale, baseline single-pass quality metric, expected lift, eval set, cost-cap.
3. Stance prompts under `sportlegion_ai/prompts/debate/{stance_name}/`; judge prompt under `sportlegion_ai/prompts/debate/judge_<flavour>.md`. All [ADR-0048](docs/adr/0048-prompt-versioning-and-lifecycle.md) discipline applies.
4. Eval gate: ≥ 5pp lift on the target metric, ≤ 2pp regression on safety, within cost-cap.
5. Add the enrolment row to `ops/config/debate_enrolment.yaml`.

### New sport in the catalog ([ADR-0061](docs/adr/0061-sport-catalog.md))

1. Add a row to the seed migration (or a new migration extending the catalog).
2. Required fields: `code` (snake_case), `name_i18n` for at least `en` + the locale of the requesting operator, `family` (closed enum), `olympic_status`, `physical_intensity` (1-5), `medical_attention_tier` (1-3).
3. Reviewer cross-checks `medical_attention_tier` against sibling sports — Tier-3 routes through Safety + Debate Graph.
4. PR notes the operator request triggering the addition; no speculative additions.

### New session format ([ADR-0062](docs/adr/0062-session-formats.md))

The format enum is closed — adding a sixth value requires an ADR amendment, not a PR. If you think you need one, write the amendment first; it forces the explicit trade-off discussion.

### New membership plan ([ADR-0063](docs/adr/0063-visit-and-membership-pricing.md))

1. Admin UI creates the plan; it lands as a `membership_plan` row.
2. Required: `code`, `name_i18n`, `visit_mode`, `location_scope` (single | all_locations), `price`, `currency`, `billing_period`, `included_session_formats[]`, `visit_allowance` + `visits_per_period` (if capped).
3. Stripe Price (or Razorpay / Cashfree equivalent) created in parallel via [ADR-0068](docs/adr/0068-subscription-billing.md) provider; ID stored on the plan row.
4. Activate via feature flag for first 30 days to gather signups data before fully launching.

### New wearable provider ([ADR-0064](docs/adr/0064-wearables-integration.md))

1. Implement `WearableAdapter` Protocol under `sportlegion_booking/wearables/adapters/{provider}/`.
2. Pull only the minimum scopes needed (no GPS polylines, no medical-grade ECG, no friend graph).
3. Token storage: column-encrypted, key per [ADR-0038](docs/adr/0038-secrets-rotation-policy.md).
4. Webhook signature verification before any state change. Failures fail-closed.
5. One-time consent disclosure UI before the first connect; record `consent_version`.
6. Implement `revoke()` — provider-side revocation called within 60 seconds on user disconnect / `DELETE /v1/me`.

### New exercise in the library ([ADR-0065](docs/adr/0065-workout-programming-model.md))

1. Add a row to the `exercise` table via admin UI or seed migration.
2. Required: `code`, `name_i18n`, `family`, `metric_kind` (drives session_set CHECK constraint), `intensity_default`, `medical_attention_tier`.
3. Tier-3 exercises (heavy plyometrics, advanced barbell movements with concussion risk) require contraindication notes filled in `contraindications_i18n`.
4. `equipment_required[]` references the resource catalog ([ADR-0067](docs/adr/0067-equipment-and-resource-booking.md)) — list resource codes that the exercise needs.

### New resource (court / lane / rack / etc.) ([ADR-0067](docs/adr/0067-equipment-and-resource-booking.md))

1. Insert into `resource` table — `code` (unique per location), `resource_kind` (closed enum), `sport_id` (NULL for multi-sport), `capacity_max`, `quantity` (for fungible pools), `setup_minutes` / `teardown_minutes` if non-zero.
2. Confirm conflict-detection invariant: the EXCLUDE constraint should cover `(resource_id, resource_instance_idx, buffered_range)` — review the migration explicitly.
3. If shared-capacity (`capacity_max > 1`), the booking flow uses `resource_slot` table + counter, not exclusion constraint.
4. Coupling check: if a `Service` reserves this resource via `default_resource_id`, ensure self-led bookings are mutually excluded.

### New HITL `review_kind` ([ADR-0069](docs/adr/0069-human-in-the-loop-interrupt-pattern.md))

1. Adding a new `review_kind` value requires an ADR amendment, not a PR — keeps the SLA budgets, pool routing, and observability cardinality bounded. Open the amendment first, get review, then add the enum entry.
2. The amendment specifies: tier (P0/P1/P2), default reviewer pool, trigger condition (which graph node interrupts), confidence threshold (or "always"), expected SLA, expected weekly volume.
3. Update `ops/config/hitl_thresholds.yaml` with the new kind's threshold (if confidence-driven). Calibration job will tune it over the first 30 days.
4. Wire the `interrupt(HITLPayload(review_kind=NEW_KIND, ...))` call in the relevant LangGraph node.
5. Add a row in the admin Review Queue UI with the right form schema for `reviewer_edits` (per-kind structured edit form).
6. Add a counter to `hitl_review_resolved_total` cardinality budget review — if cardinality exceeds 50 unique kinds, refactor.

### New reviewer pool ([ADR-0069](docs/adr/0069-human-in-the-loop-interrupt-pattern.md))

1. Adding a new pool (beyond `safety_reviewer_human` / `billing_reviewer` / `ops_reviewer`) requires an ADR amendment.
2. The amendment names the new role on `RoleMembership`, the staffing model (specialist vs general), and the routing logic (which `review_kind` values default to this pool).
3. Update the admin Review Queue UI authorization filter — only items in the pool the user has membership for show up as claimable.

### New feature flag

1. Declare type (Release / Experiment / Operational / Permission) per [ADR-0034](docs/adr/0034-feature-flags-progressive-delivery.md).
2. Release flags carry a `target_removal_date` in the metadata.
3. Evaluation goes through `UnleashClient` local cache (**15s TTL** — the SDK default); on Unleash unavailability it is **fail-static**, not fail-open — the SDK keeps serving its last fetched state from the backup file, so an enabled flag stays enabled. Therefore any kill switch must also have a second tier (env var or Vault key) evaluated first.

### New few-shot example ([ADR-0027](docs/adr/0027-few-shot-examples-as-versioned-files.md))

1. Add the example via the admin endpoint (or seed migration for bootstrapping), not a Python constant.
2. `output_json` is validated against the intent's Pydantic schema on write.
3. If it's meant as a "gold standard" seed for fine-tuning ([ADR-0040](docs/adr/0040-fine-tuning-strategy.md)), also flag `is_gold_standard = true`.

### New migration

1. `make migrate-create svc=<service> name=<descriptive>` — review the generated DDL. Each service owns its own alembic tree per ADR-0072, so a bare `alembic` invocation targets nothing.
2. Make it idempotent: `IF NOT EXISTS`, `DO` blocks for enums, inspector guards.
3. If the change is breaking (drop / rename / narrow), split into expand → migrate → contract across releases.
4. PR description names the lock class and estimated duration.

### New test

1. Pick the marker: `@pytest.mark.unit`, `@pytest.mark.integration`, `@pytest.mark.e2e`, `@pytest.mark.slow`.
2. Integration tests spin up real services via `testcontainers`.
3. Security tests for AI threats live in `sportlegion_ai/tests/security/`; web threats in `sportlegion_booking/tests/security/`.
4. Property-based tests use `hypothesis`.

### New API endpoint or breaking change ([ADR-0036](docs/adr/0036-api-versioning-and-deprecation.md), [ADR-0070](docs/adr/0070-inter-service-contracts-openapi.md))

1. Endpoint declared with full Pydantic Request/Response models, explicit `responses={}` (including RFC 7807 error shapes), `tags`, `summary`. No implicit dict payloads.
2. Run `make openapi-export` locally — verify `docs/api/openapi-v{N}.json` regenerates cleanly.
3. CI runs `oasdiff` between `master` and the PR-regenerated spec. Breaking changes (per [ADR-0036](docs/adr/0036-api-versioning-and-deprecation.md) classification) without URL-path version bump fail CI.
4. CI regenerates `_generated.py` for `sportlegion_bot/clients/booking/v{N}/` and `sportlegion_ai/clients/booking/v{N}/`. Uncommitted diff in `_generated.py` fails CI.
5. Schemathesis contract tests run in CI — server response must validate against the declared schema.
6. Add a Postman collection update if customer-facing.

### New external dependency

1. Add via `uv add --optional <service> <pkg>` (or `--optional dev` for tooling); plain `uv add` targets the intentionally-empty base dependency list.
2. Run `make security-scan` before committing — CVE-affected additions need a waiver.
3. Check the license against `ops/security/licenses.allowlist.yaml`.
4. If it's a provider with a credential, add to the rotation schedule in [ADR-0038](docs/adr/0038-secrets-rotation-policy.md).

## Security-sensitive zones (extra review)

Changes inside these paths require close review and adversarial test cases. An AI agent proposing changes here should flag the sensitivity explicitly in the PR description.

| Path | Sensitivity |
| --- | --- |
| `sportlegion_booking/api/*/dependencies/auth.py` | Authentication / authorization logic |
| `sportlegion_booking/security/sanitiser.py` | Log sanitisation |
| `sportlegion_booking/payments/*` | Payment flows |
| `sportlegion_ai/pipeline/safety_agent.py` | AI safety reviewer |
| `sportlegion_ai/tools/*` | Tool dispatch to the LLM |
| `sportlegion_ai/skills/*` | Composite AI capabilities ([ADR-0052](docs/adr/0052-ai-skills-above-tools.md)) |
| `sportlegion_ai/prompts/*` | Versioned prompts — eval gate + CHANGELOG mandatory ([ADR-0048](docs/adr/0048-prompt-versioning-and-lifecycle.md)) |
| `sportlegion_ai/graphs/debate/*` | Multi-agent debate subgraph ([ADR-0054](docs/adr/0054-multi-agent-debate.md)) |
| `sportlegion_ai/training/*` | Fine-tuning pipeline |
| `sportlegion_bot/adapters/*` | Messenger ingress adapters ([ADR-0057](docs/adr/0057-multi-messenger-ingress.md), [ADR-0059](docs/adr/0059-omnichannel-messenger-gateway.md)) |
| `sportlegion_booking/auth/oauth/*` | OAuth identity providers — Apple / Yandex / Telegram Login adapters in particular ([ADR-0058](docs/adr/0058-oauth-identity-providers.md)) |
| `sportlegion_booking/wearables/*` | Wearables tokens, biometric data ingestion ([ADR-0064](docs/adr/0064-wearables-integration.md)) |
| `sportlegion_booking/billing/subscriptions/*` | Subscription provider integration; webhook handlers; reconciliation ([ADR-0068](docs/adr/0068-subscription-billing.md)) |
| `sportlegion_booking/booking/capacity.py` | Atomic capacity / visit counter increments ([ADR-0063](docs/adr/0063-visit-and-membership-pricing.md), [ADR-0066](docs/adr/0066-class-capacity-waitlist-skill-levels.md)) — race-safety critical |
| `sportlegion_ai/hitl/*` | Human-in-the-loop interrupt logic, review queue routing, reviewer-feedback flywheel ([ADR-0069](docs/adr/0069-human-in-the-loop-interrupt-pattern.md)) — fail-closed P0 path |
| `ops/config/hitl_thresholds.yaml` | Confidence thresholds driving HITL interrupts; PR-reviewed; calibration-job-proposed PRs require human merge ([ADR-0069](docs/adr/0069-human-in-the-loop-interrupt-pattern.md)) |
| `ops/secrets/*` | Secret material (SOPS-encrypted) |
| `ops/security/*` | Dependency waivers, license allowlist |
| `alembic/versions/*` | Schema changes |

## Documentation hygiene

- Any change to a **bilingual** file (README / CONTRIBUTING / SECURITY / ARCHITECTURE / DESIGN) updates both the `*.md` and the `*.ru.md` version in the same commit. CI verifies heading-count parity.
- A change to the AI pipeline often implies an update to [ADR-0016](docs/adr/0016-rag-as-langgraph-stategraph.md) references. Don't leave the narrative ADR stale while the code evolves.
- Diagrams live in [docs/diagrams/](docs/diagrams/) as Mermaid files; embed them in narrative docs via markdown include. Do not maintain duplicates.
- Proposed ADRs move to Accepted when the corresponding code lands and the decision survives first contact with reality. Update the ADR's `Revision history` line; don't silently edit body text.

## What AI agents should **not** do without explicit human go-ahead

- Push to `master` or `dev`.
- Delete ADRs, post-mortems, or runbooks.
- Change `pyproject.toml` tool pinning.
- Rotate secrets (this is a two-person human operation per [ADR-0038](docs/adr/0038-secrets-rotation-policy.md)).
- Create PRs that bundle unrelated changes (architectural rule AND security policy AND cosmetic rename).
- Modify CI workflows that run with write permissions.
- Merge their own PRs.

## When conventions conflict

If an AI agent finds two rules that appear to contradict each other, the order of precedence is:

1. Hard rules in this file (Section "Hard rules").
2. The most recent ADR whose status is `Accepted`.
3. The relevant `Proposed` ADR.
4. [CONTRIBUTING.md](CONTRIBUTING.md).
5. [DESIGN.md](docs/DESIGN.md) / [ARCHITECTURE.md](docs/ARCHITECTURE.md).

If the contradiction persists, stop and ask a human. Do not silently pick one.

## Related

- [CONTRIBUTING.md](CONTRIBUTING.md) — the human-contributor guide; overlapping content, richer narrative.
- [docs/ROADMAP.md](docs/ROADMAP.md) — phase-by-phase plan of what to build when.
- [docs/adr/README.md](docs/adr/README.md) — full ADR index.
- [docs/incident-response.md](docs/incident-response.md) — what to do when something goes wrong.
