# 0027. Few-shot examples as versioned markdown in the repository

- **Status:** Proposed
- **Date:** 2026-08-05
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-14 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one). · 2026-08-05 — storage settled on versioned files under `sportlegion_ai/few_shots/`, aligned with the prompt lifecycle of [ADR-0048](0048-prompt-versioning-and-lifecycle.md) and with `sportlegion_ai` having no relational store per [ADR-0072](0072-database-per-service.md).

## Context

Few-shot examples are short input/output pairs injected into a prompt to teach the model the expected answer shape for a given intent category. "For `contraindications`, here are three example questions and the form an answer should take; now handle this new one." Well-chosen examples are one of the most cost-effective ways to steer model behaviour without fine-tuning.

Two places to store them:

1. **In the repository, as files.** Examples are part of a deployed artefact. Change is a pull request: reviewed, diffed, blamed, revertible. Git is the version store.
2. **PostgreSQL, managed through an admin UI.** Examples are data. Change is a PATCH in the admin app; it takes effect on the next request. History is a database version column plus an audit log entry.

Three facts decide it.

**`sportlegion_ai` holds no relational store.** Per [ADR-0072](0072-database-per-service.md), the AI service's state lives in Qdrant and object storage; it has no `database_url` and no database of its own. Option 2 therefore is not "add a table" — it is either provisioning a database for a service designed without one, or a cross-service call to `sportlegion_booking` on the path of every LLM call. Both buy governance by spending architecture.

**Examples are prompt source, and prompt source already lives in files here.** [ADR-0048](0048-prompt-versioning-and-lifecycle.md) governs `sportlegion_ai/prompts/` — system prompts, node prompts and canned responses are versioned markdown with YAML frontmatter and a mandatory per-prompt CHANGELOG. A few-shot pack is the same kind of artefact as the prompt it is injected into, edited by the same people at the same moment for the same reason. Splitting the two across a file tree and a database table means every wording change is coordinated across two systems with two review paths and two rollback procedures.

**Git already provides what the database option was reaching for.** Versioning, rollback, audit of who changed what and when, review before a change reaches production, and diffs — these are the whole argument for Option 2, and they are the native behaviour of a file in a repository. The remaining genuine advantage of the database is *edit latency*: a non-developer changing wording without a deploy.

## Decision

### Examples live in `sportlegion_ai/few_shots/`, one markdown file per intent

```text
sportlegion_ai/few_shots/
├── README.md                 # layout, frontmatter contract, how to add an intent
├── contraindications.md      # one file per intent
├── recovery.md
└── booking_help.md
```

Each file carries YAML frontmatter in the same shape [ADR-0048](0048-prompt-versioning-and-lifecycle.md) mandates for prompts, then one `## {locale}` section per BCP 47 locale, then numbered example pairs inside that section. The file is the pack; the section is the locale-scoped pack; the order of examples in the section is their rank.

Markdown rather than YAML or JSON because the payload is prose. A reviewer approving a change to how the system talks about contraindications needs to read that prose in a pull-request diff, not to count indentation levels in a quoted scalar.

### The loader parses at import and validates against the intent's output schema

`FewShotPacks.load()` reads the directory once at process start and builds `dict[(intent, locale), list[Example]]`. Each example's output block is validated against the structured-output schema that intent's generator node emits into ([ADR-0025](0025-structured-output-default.md)) — the same Pydantic model, so an example that could never be a valid answer fails at startup rather than steering a production response.

Startup, not per call: the file cannot change under a running process, so re-reading it would be work with no possible new result. A malformed pack is a boot failure, which is the correct blast radius — it is caught in CI, before any deploy.

### The cache boundary stays where ADR-0023 puts it

The few-shot block is byte-identical across every request between deploys, so it sits inside the cached prefix rather than forcing the boundary earlier:

- **Anthropic**: `cache_control` stays at the end of block 3 (few-shot). System prompt, tools and examples are all cached.
- **OpenAI / DeepSeek / xAI**: automatic prefix matching extends through block 3 on every call.
- **Gemini**: implicit caching behaves the same way.

This is the shape [ADR-0023](0023-prompt-construction-order-and-caching.md) was designed for. A database-backed pack would have cost the few-shot block its guaranteed caching — 20–40% of the static prefix — on every call forever, in exchange for edit latency measured against a deploy pipeline that already runs in minutes.

### Versioning, rollback and audit are git

- **Version**: the `version` field in frontmatter, bumped in the same commit, plus the commit itself.
- **Rollback**: revert the commit. The previous content is not "kept for rollback" — it is in history, which is stronger.
- **Audit**: `git log --follow sportlegion_ai/few_shots/contraindications.md` answers who changed which example, when, and — through the PR — why. No `audit_logs` wiring, no `updated_by_user_id` column, no admin mutation path to secure.
- **CHANGELOG**: each intent file carries a `## Changelog` section, mirroring the per-prompt CHANGELOG requirement of [ADR-0048](0048-prompt-versioning-and-lifecycle.md).

### Observability

- `few_shot_pack_examples{intent, locale}` — gauge, set at load. A pack that silently shrinks shows up here.
- `few_shot_pack_missing_total{intent, locale}` — counter, incremented when a call requests a pack that does not exist. A new intent shipped without examples surfaces immediately.
- Load failures are startup failures, so they need no metric — they are a crash and an alert.

## Consequences

**Easier:**

- No database for a service that has none, and no cross-service call on the LLM path.
- Examples and the prompts they are injected into move together, in one commit, through one review.
- Full prompt-prefix caching retained on every provider.
- Rollback is `git revert`; history is complete and free.
- A bad example is caught by schema validation at boot and by review before that — two gates ahead of production, both automatic.

**Harder:**

- **A wording change requires a developer and a deploy.** This is the real price. Accepted: for contraindications content — the domain where a badly-worded example does actual harm — review before production is worth more than five-minute edits. Revisit if the volume of wording changes ever makes the deploy path the bottleneck.
- Non-developers cannot edit examples. The admin panel ([ADR-0044](0044-admin-panel-sqladmin-mvp.md)) therefore has no few-shot surface, and should not grow one without superseding this ADR.
- A/B testing wording means shipping two packs behind a feature flag ([ADR-0034](0034-feature-flags-progressive-delivery.md)) rather than tweaking a `rank` column.
- Locale coverage is a review responsibility. Nothing stops a pull request adding an `en-US` example and forgetting the other Tier-1 locales; the `few_shot_pack_examples` gauge makes the gap visible after the fact, not before.

## Alternatives considered

### PostgreSQL table with an admin CRUD surface

Governance-rich on paper: non-developers maintain examples, a bad example is fixed without a release, edits carry an audit trail. Rejected because the audit trail, the versioning and the review gate are things git already does, and because `sportlegion_ai` has no relational store — adopting this means giving the service a database, or a synchronous dependency on another service inside every LLM call. It also permanently costs the few-shot block its prompt-cache residency. The one advantage that survives scrutiny is edit latency, and that is the advantage this project is least short of.

### Hardcoded in a Python module

A `FEW_SHOT_PACKS: dict[Intent, list[Example]]` constant. Same caching and versioning properties as the chosen option — the difference is entirely reviewability. Prose belongs in prose files: a diff of a markdown paragraph reads as English, a diff of a triple-quoted string inside a dict literal reads as Python. Rejected on that alone.

### YAML / JSON files loaded at startup

Structurally identical to the decision; only the serialisation differs. Rejected because the examples are multi-paragraph prose with formatting, and both formats turn that into escaped scalars that are unreadable in review — the exact activity this decision optimises for.

### In-memory `PackRegistry` refreshed every N minutes from Postgres

Carries the database's costs and adds a staleness window: an editor who fixes a bad example still sees the old one in production for up to N minutes. Rejected — with files there is nothing to refresh.

### Per-intent `CachedContent` resources on Gemini

Create a `CachedContent` per (intent, locale) once, reference it by ID. Economically interesting for very hot intents, but the lifecycle work (rotation on edit, cleanup on delete, multi-region replication) is not worth it while ordinary prefix caching already covers the block. Revisit if a single intent comes to dominate traffic.

### Fine-tune a model instead of few-shot

Fundamentally different trade-off. Fine-tuning locks into a vendor, requires example curation at scale, and produces an opaque artefact. Few-shot is reversible, transparent, and model-agnostic — it moves with [ADR-0024's](0024-multi-provider-chat-model-router.md) router without re-training. The right answer if the system scales to thousands of examples per intent; not the right starting point.
