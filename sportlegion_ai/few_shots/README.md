# `sportlegion_ai/few_shots/`

Few-shot packs are versioned artefacts. This directory is governed by [ADR-0027](../../docs/adr/0027-few-shot-examples-as-versioned-files.md) — read that ADR before adding, editing, or moving anything here.

The short version: examples are prompt source, prompt source lives in git, and git is the version store. There is no database table and no admin CRUD surface for these — a wording change is a pull request.

## Layout

```text
few_shots/
├── README.md                 # this file
├── contraindications.md      # one file per intent, named exactly as the intent
├── recovery.md
└── booking_help.md
```

One file per intent. The filename stem **is** the intent key — `contraindications.md` serves intent `contraindications`. There is no mapping table to keep in sync.

## Every pack file starts with YAML frontmatter

The same shape [ADR-0048](../../docs/adr/0048-prompt-versioning-and-lifecycle.md) mandates for prompts, so both kinds of artefact validate through one code path:

```markdown
---
name: few_shots.contraindications
version: 1.0.0
output_schema: sportlegion_ai.schemas.ContraindicationAnswer
last_eval_date: 2026-08-05
last_eval_score: null            # populated by CI after eval run
linked_adrs: [ADR-0027, ADR-0025, ADR-0023]
---
```

`output_schema` is load-bearing: every example's output block is validated against that Pydantic model at boot ([ADR-0025](../../docs/adr/0025-structured-output-default.md)). An example that could not be a valid answer is a startup failure, not a production surprise.

## Body structure

One `## {locale}` section per BCP 47 locale, then numbered example pairs. Order inside a section is rank — the loader takes the first N, default 5.

````markdown
## en-US

### 1

**Input:**

Can I train legs if my knee hurts after yesterday's squats?

**Output:**

```json
{"answer": "...", "escalate_to_human": false, "sources": []}
```
````

The input is prose because a user's question is prose. The output is a fenced `json` block because it has to parse and validate.

## Adding an intent

1. Create `{intent}.md` with the frontmatter above.
2. Write examples for **every** Tier-1 locale in [ADR-0116](../../docs/adr/0116-i18n-architecture.md). A pack with only `en-US` will load and will quietly serve nothing to everyone else — the `few_shot_pack_examples{intent, locale}` gauge is what surfaces that, after the fact.
3. Add a `## Changelog` section at the bottom, first entry `1.0.0`.
4. Open a pull request. Review is the gate that a database's admin UI would not have given you.

## Editing an example

Bump `version` in the frontmatter in the same commit (semver, same rules as prompts: major for a schema or structural change, minor for intentional wording, patch for a typo), and add a `## Changelog` line saying why. Rollback is `git revert`, not a flag.
