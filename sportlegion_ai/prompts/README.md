# `sportlegion_ai/prompts/`

Prompts are versioned artefacts. This directory is governed by [ADR-0048](../../docs/adr/0048-prompt-versioning-and-lifecycle.md) — read that ADR before adding, editing, or moving anything here.

## Layout

```text
prompts/
├── agents/                  # system prompts for Retrieval / Synthesis / Safety agents (ADR-0028)
│   ├── retrieval_agent/
│   │   ├── system.md        # current version
│   │   ├── CHANGELOG.md     # per-prompt revision history (mandatory)
│   │   └── archive/         # older versions kept for rollback + replay
│   ├── synthesis_agent/
│   └── safety_agent/
├── nodes/                   # single-purpose prompts for StateGraph nodes
│   ├── intent_router.md
│   ├── model_router.md
│   ├── grounding_check.md
│   ├── query_reformulator.md   # Self-RAG critic loop, ADR-0050
│   └── canned_responses/
│       ├── off_topic.md
│       ├── grounding_fallback.md
│       └── human_handoff.md
└── templates/               # Jinja2 templates when ChatPromptTemplate isn't enough
```

## Every prompt file starts with YAML frontmatter

```markdown
---
name: retrieval_agent.system
version: 1.0.0
target_model: claude-haiku-4-5-20251001
output_schema: sportlegion_ai.schemas.RetrievalPlan
last_eval_date: 2026-04-24
last_eval_score: null            # populated by CI after eval run
linked_adrs: [ADR-0028, ADR-0026]
vars:
  - name: locale
    type: str
  - name: available_tools
    type: list[ToolSpec]
---

You are the Retrieval Agent for SportLegion…
```

Field meanings and required values: see [ADR-0048 §Frontmatter schema](../../docs/adr/0048-prompt-versioning-and-lifecycle.md#frontmatter-schema).

## Semver rules

- **Major** — output schema, target model family, or instruction structure changed; expect behavioural shift.
- **Minor** — intentional wording tweak aimed at measurable quality change.
- **Patch** — typo, formatting, whitespace; no behaviour change.

## Change process (summary — the full rules live in ADR-0048)

1. Edit the prompt, bump `version`, clear `last_eval_date`.
2. Write a `CHANGELOG.md` entry in the same directory with the reason, the expected effect, and any linked incident/issue.
3. CI runs the eval harness for this prompt against the regression set (min 100 cases for agent prompts, 30 for node prompts).
4. On pass, CI writes `last_eval_date` and `last_eval_score` back into the frontmatter as a bot-authored commit.
5. Reviewer checks: diff, eval delta, CHANGELOG, linked ADRs.
6. Merge → release pipeline auto-archives the previous version into `archive/` before the new one ships.

## Rollback

Rolling back a prompt is a file-move operation:

```bash
cd sportlegion_ai/prompts/agents/retrieval_agent/
mv system.md archive/system-v2.1.0.md
cp archive/system-v2.0.0.md system.md
# commit, PR, ship
```

Each prompt directory holds at most one non-archived version at a time. The `PromptRegistry` only ever serves the non-archived file.

## What lives here vs. elsewhere

| Artefact | Location | Rationale |
| --- | --- | --- |
| System prompts (agent behaviour) | `agents/` | Code — PR-reviewed |
| Node prompts (router, critic, etc.) | `nodes/` | Code — PR-reviewed |
| Canned responses (copy) | `nodes/canned_responses/` | Code for now; revisit if admin-editable copy becomes a requirement |
| Few-shot examples | Postgres `few_shot_examples` table | Data — admin-editable ([ADR-0027](../../docs/adr/0027-few-shot-examples-as-versioned-files.md)) |
| User-authored content (chat messages) | Runtime only, never here | Injection-defence boundary ([ADR-0029](../../docs/adr/0029-ai-security-posture.md)) |

## Do not

- Do not concatenate untrusted user input into any prompt template's `system` slot. User content goes into the `user_message` and `context` slots per [ADR-0023](../../docs/adr/0023-prompt-construction-order-and-caching.md) cache-boundary ordering.
- Do not reference prompts by file path in code. Use `PromptRegistry.get(name)` with the fully-qualified prompt name.
- Do not skip the eval gate because the change "is just a typo." If it's really just a typo, it's a patch-version bump and CI will pass instantly; the gate is cheap for small changes and catches the "I said it was a typo but I also tweaked the instruction" slip.
- Do not edit files in `archive/`. Archives are immutable historical snapshots.
