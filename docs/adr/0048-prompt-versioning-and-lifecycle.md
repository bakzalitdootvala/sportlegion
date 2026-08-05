# 0048. Prompt versioning and lifecycle

- **Status:** Proposed
- **Date:** 2026-04-22
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-22 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Prompts are the single biggest behavioural surface in an LLM system. Small wording changes — "be concise" added to a system prompt, a few-shot example reworded, the order of instructions flipped — produce measurable deltas on user-facing quality. Treating prompts as string literals inlined in code has three failure modes:

1. **Reproducibility loss** — a Langfuse trace from three weeks ago cannot be replayed, because the prompt that produced it lives in a git blob nobody remembers.
2. **Unreviewable changes** — prompt tweaks buried in a 400-line PR slip past code review; nobody notices that the safety-reviewer prompt quietly lost its "refuse medical advice" clause.
3. **No rollback primitive** — "revert that prompt change" means a code rollback, which drags unrelated code with it.

[ADR-0022](0022-langchain-langgraph-role-split.md) established LangChain/LangGraph/Langfuse role separation. [ADR-0040](0040-fine-tuning-strategy.md) established a mandatory eval gate for model changes. Neither covers prompts as first-class versioned artefacts. This ADR fills that gap.

Prompts are **not** few-shot examples. Few-shot examples are data, administered by non-engineers, live in Postgres and fetched per call ([ADR-0027](0027-few-shot-examples-as-versioned-files.md)). Prompts are code — reviewed via PR, live in the repo, change only through engineering workflow.

## Decision

### Folder layout

```
sportlegion_ai/prompts/
├── README.md                        # conventions, how to add a new prompt
├── agents/
│   ├── retrieval_agent/
│   │   ├── system.md                # current system prompt
│   │   ├── CHANGELOG.md             # per-prompt revision history with eval results
│   │   └── archive/
│   │       └── system-v1.2.0.md     # snapshot of older versions (kept for rollback + replay)
│   ├── synthesis_agent/
│   └── safety_agent/
├── nodes/
│   ├── intent_router.md
│   ├── model_router.md
│   ├── grounding_check.md
│   ├── query_reformulator.md        # used by Self-RAG loop, ADR-0050
│   └── canned_responses/
│       ├── off_topic.md
│       ├── grounding_fallback.md
│       └── human_handoff.md
└── templates/
    └── rag_query.jinja2             # used when parameterisation exceeds ChatPromptTemplate
```

- `agents/` — system prompts for the three agents in [ADR-0028](0028-multi-agent-role-decomposition.md).
- `nodes/` — single-purpose prompts for individual StateGraph nodes.
- `templates/` — Jinja2 templates for content that needs richer control flow than LangChain's `ChatPromptTemplate` offers.

### Frontmatter schema

Every prompt file (both `.md` and `.jinja2`) begins with YAML frontmatter:

```markdown
---
name: retrieval_agent.system
version: 2.1.0
target_model: claude-haiku-4-5-20251001
output_schema: sportlegion_ai.schemas.RetrievalPlan
last_eval_date: 2026-04-20
last_eval_score: 0.91
linked_adrs: [ADR-0028, ADR-0026, ADR-0050]
vars:
  - name: locale
    type: str
  - name: user_display_name
    type: str | None
  - name: available_tools
    type: list[ToolSpec]
---

You are the Retrieval Agent…
```

Fields:

| Field | Meaning |
| --- | --- |
| `name` | Fully-qualified identifier, dot-separated (e.g., `retrieval_agent.system`). Used as the key in `PromptRegistry`. |
| `version` | Semver-like. **Major** — output schema, target model, or instruction structure changed; expect behaviour shift. **Minor** — wording tweak with measurable quality intent. **Patch** — typo, formatting, no behaviour change. |
| `target_model` | Recommended model (pinned per [ADR-0049](0049-ai-model-version-pinning.md)). Prompt can be used with other models but eval is only guaranteed against this one. |
| `output_schema` | Pydantic class path ([ADR-0025](0025-structured-output-default.md)). Enforces that prompt and schema stay in lockstep. |
| `last_eval_date` | Date the prompt last passed the eval gate. Stale prompts (>90 days) emit a warning in CI. |
| `last_eval_score` | Float in [0, 1]. Must exceed the configured threshold for this prompt class (agent prompts: 0.85; node prompts: 0.80; canned responses: N/A). |
| `linked_adrs` | ADRs that govern this prompt's contract. Reviewer cross-check: a change to an ADR implicated here triggers re-eval. |
| `vars` | Typed variable declarations. `PromptBuilder` validates supplied variables match (type + presence) before rendering. |

### PromptRegistry at runtime

- On app startup, `PromptRegistry` walks `sportlegion_ai/prompts/`, parses every file's frontmatter, computes SHA-256 of the body (frontmatter excluded), loads into memory keyed by `name`.
- Assertions at boot (refuse to start on any failure):
  - `output_schema` resolves to a real Pydantic class.
  - `target_model` is present in the model registry ([ADR-0049](0049-ai-model-version-pinning.md)).
  - `linked_adrs` exist.
  - `vars` are a valid Pydantic-compatible type spec.
  - No duplicate `name`.
- Prompts are served by `name` only. Code does **not** reference `version` — the registry always returns the current version. Older versions in `archive/` are for human rollback/audit, not runtime.
- To roll back: move `agents/retrieval_agent/system.md` → `archive/system-v2.1.0.md`, copy `archive/system-v2.0.0.md` → `agents/retrieval_agent/system.md`, ship. Each prompt directory has at most one non-archived version at a time.

### Observability and traceability

- Every Langfuse generation records:
  - `prompt_name` — e.g., `retrieval_agent.system`.
  - `prompt_version` — e.g., `2.1.0`.
  - `prompt_sha256` — first 16 hex chars.
- Prometheus labels: `ai_llm_call_total{prompt_name, prompt_version, model, outcome}`.
- On trace replay (e.g., debugging a production incident), the combination `(prompt_name, prompt_version, prompt_sha256, model)` is sufficient to reproduce the prompt input byte-for-byte.

### Change process

1. Author edits a prompt in a branch. Frontmatter `version` bumped per semver rules above. `last_eval_date` cleared (empty).
2. CI runs `pytest sportlegion_ai/eval/prompts/{prompt_name}/` against the regression set for that prompt (minimum 100 examples for agent prompts, 30 for node prompts; see [ADR-0040](0040-fine-tuning-strategy.md) for the eval-harness conventions reused here).
3. Eval must pass the threshold (0.85 agents / 0.80 nodes) on the new prompt, and must not regress by more than 2 percentage points against the archived previous version on the shared eval set.
4. On pass, CI writes `last_eval_date` and `last_eval_score` into the frontmatter as part of the PR (via a bot-authored commit). Human reviewer never sets these by hand.
5. Reviewer checks: diff of prompt body, eval scores, `CHANGELOG.md` entry in the same directory (mandatory: reason for change, eval delta, linked incident/issue if any).
6. Merge → archived version auto-saved by release pipeline before the new one ships.

### CHANGELOG.md per prompt

Each prompt directory carries its own `CHANGELOG.md` with entries in reverse-chronological order:

```markdown
## 2.1.0 — 2026-04-20

**Why:** retrieval quality dipped 4pp on Russian queries after Qdrant reindex (see incident I-2026-04-15).
**What changed:** added explicit "prioritise Russian-language documents when locale=ru" instruction.
**Eval:** ru-subset score 0.79 → 0.88; en-subset unchanged at 0.92.
**Author:** @nikita

## 2.0.0 — 2026-03-12
...
```

### Prompt injection defence posture

- Prompts are **repo code**, not runtime-mutable. An attacker cannot modify a prompt without a PR — the same blast radius as any other code change.
- User-authored content (chat messages, document content retrieved from the corpus) **never** concatenates into the system-prompt slot. It occupies the `user_message` and `context` slots per [ADR-0023](0023-prompt-construction-order-and-caching.md) cache-boundary placement.
- The `PromptBuilder` refuses to substitute into any variable whose name contains the substring `system` or `instruction` — belt-and-braces against template-name mistakes.
- Injection-defence posture for runtime inputs lives in [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) and [ADR-0029](0029-ai-security-posture.md); this ADR governs the prompts themselves.

### Eval harness reuse

The per-prompt regression eval uses the same harness described in [ADR-0040](0040-fine-tuning-strategy.md) §Eval gate. A prompt change and a fine-tune both pass through the same framework — one regression set per target task (e.g., `retrieval_quality.jsonl`), the prompt-change CI just runs it against the new prompt + pinned model, the fine-tune CI runs it against the stock prompt + candidate model.

## Consequences

**Easier:**
- Every generation in Langfuse traces back to a specific prompt version and SHA — true reproducibility.
- Prompt changes go through the same review/eval discipline as code, with a visible diff and CHANGELOG entry.
- Rollback is a file-move, not a git revert cascade.
- New contributors have a single directory to look at when asking "what does the safety agent actually say?"

**Harder:**
- Every prompt change now requires eval runs in CI; prompt iteration is slower than "just edit the string literal."
- Discipline of maintaining CHANGELOG.md and frontmatter across ~10 prompts initially, more over time.
- A prompt change to a prompt used by multiple skills ([ADR-0052](0052-ai-skills-above-tools.md)) must re-eval all dependent skills; dependency tracking belongs in the CI harness.

## Alternatives considered

### Prompts as inline string constants in Python

Zero overhead, no versioning. The state prompts evolve into six months later. **Rejected with prejudice.**

### DB-backed prompts with admin UI

Tempting, since few-shot examples already live in Postgres ([ADR-0027](0027-few-shot-examples-as-versioned-files.md)). But prompts control system behaviour at a deeper layer than few-shots; letting a non-engineer edit the safety-agent system prompt through a web form is not a feature we want. **Rejected for system-behaviour prompts.** Canned-response content is borderline — left in files for consistency, revisited if admin-editable canned responses become a real requirement.

### External prompt registry (PromptLayer, LangSmith, Helicone)

Off-stack dependency, SaaS vendor lock-in, trust boundary crossing for what is fundamentally source code. Inconsistent with the self-hosted-observability posture of [ADR-0022](0022-langchain-langgraph-role-split.md). **Rejected.**

### Single giant `prompts.py` module with strings

Same as inline literals, just centralised. Still no versioning, still no eval coupling, still no per-prompt changelog. **Rejected.**
