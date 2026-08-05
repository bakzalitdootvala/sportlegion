# 0054. Multi-agent debate as a reusable subgraph pattern

- **Status:** Proposed
- **Date:** 2026-04-23
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-23 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The baseline AI architecture has a built-in two-agent verification: Synthesis produces a `DraftAnswer`, Safety reviews it ([ADR-0028](0028-multi-agent-role-decomposition.md)). That covers the common case — "is this draft acceptable?" One reviewer, one decision, retry up to 2× per [ADR-0028](0028-multi-agent-role-decomposition.md).

There is a separate class of decisions where a single-pass agent, even with a reviewer, gives systematically worse answers than a structured *argument* between agents holding different stances. The pattern is well-studied: Du et al., *Improving Factuality and Reasoning in Language Models through Multi-Agent Debate* (2023); Chan et al., *ChatEval* (2023); Liang et al., *Encouraging Divergent Thinking in Large Language Models through Multi-Agent Debate* (2024). Empirically, debate raises factuality and reduces hallucination on questions where:

- The answer space is genuinely ambiguous (multiple defensible positions).
- Single-pass output reliably lands on a *plausible-but-wrong* answer because the model anchors on the first reasonable narrative it produces.
- A pushback step ("argue why the opposite might be right") forces the system to surface counter-evidence it would otherwise gloss over.

We do **not** want to commit at this ADR's authorship to a specific domain where debate runs in SportLegion. That choice depends on observed quality metrics (which we will only have after the baseline RAG runs in production) and on cost-benefit per intent. What we can commit to now is the **mechanism** — a reusable `DebateGraph` subgraph that any future skill, agent, or grounding step can opt into without re-inventing the orchestration each time.

## Decision

### `DebateGraph` as a registered LangGraph subgraph

Same shape as a skill ([ADR-0052](0052-ai-skills-above-tools.md)) but reusable across skills, not single-purpose. Lives at `sportlegion_ai/graphs/debate/`.

```
DebateInput
  ├─ topic                   # the question being debated, structured
  ├─ evidence                # EvidenceBundle from upstream retrieval (read-only to debate)
  ├─ stances                 # list[StanceSpec]; >= 2, default 2, hard cap 4
  ├─ rounds                  # default 2, hard cap 3
  ├─ judge_spec              # JudgeSpec — model + prompt for the judge
  └─ budget                  # max_total_tokens, max_wallclock_seconds

DebateOutput
  ├─ verdict                 # the chosen position (or "no consensus")
  ├─ winning_stance_id
  ├─ losing_stance_ids
  ├─ rationale               # judge's reasoning, short
  ├─ disclaimers             # any caveats the judge attached
  ├─ rounds_used
  └─ trace_summary           # round-by-round positions, for observability
```

### Stances: distinct prompts, structured output, no shared state

A `StanceSpec` is `(stance_id, persona_prompt_name@version, position_constraint)`. Each stance is an independent agent: it reads the topic + evidence + the *previous round's* opposing positions, and emits its own structured `Position`:

```python
class Position(BaseModel):
    stance_id: str
    claim: str                     # ≤ 280 chars, the position in one line
    reasoning: list[str]           # 3-5 short bullets
    cited_evidence_ids: list[str]  # subset of input evidence
    rebuttals_to: dict[str, str]   # {opposing_stance_id: rebuttal_text}; empty in round 1
    confidence: float              # 0-1, self-reported
```

Stance prompts live under `sportlegion_ai/prompts/debate/` per [ADR-0048](0048-prompt-versioning-and-lifecycle.md). Each stance is a separate prompt with its own CHANGELOG and eval trail. The framework does not pre-define stance personas — it only enforces the `Position` schema. Personas (e.g., "conservative-safety advocate" vs. "information-completeness advocate" vs. "policy-strict reviewer") are supplied per use case.

### Round structure

```
Round 1: each stance produces its opening Position, in parallel, given evidence only.
Round 2..R: each stance produces a revised Position, given evidence + all prior-round Positions of opposing stances.
Judge: reads all final-round Positions + the full debate transcript, emits Verdict.
```

Parallel execution within a round; serial across rounds. Wall-clock budget defaults to 12 seconds for a 2-stance × 2-round debate (matches the [ADR-0032](0032-slo-and-error-budget-policy.md) AI-response p99). Exceeding wall-clock or token budget aborts to a fallback verdict marked `verdict="no_consensus", reason="budget_exhausted"`.

### Judge

Single model per debate, runs once at the end (not per round — that turns into recursion). Judge model is one tier above the stance models (e.g., stances on Haiku, judge on Sonnet) so the judge has the headroom to weigh opposing arguments. Pinned snapshot per [ADR-0049](0049-ai-model-version-pinning.md). Judge prompt under `sportlegion_ai/prompts/debate/judge_<flavour>.md`.

`Verdict` is structured ([ADR-0025](0025-structured-output-default.md)):

```python
class Verdict(BaseModel):
    winning_stance_id: str | None        # None iff verdict == "no_consensus"
    verdict: Literal["resolved", "no_consensus", "abstain"]
    rationale: str                       # ≤ 600 chars
    disclaimers: list[str]               # disclaimer IDs from the canned-disclaimers registry
    contested_aspects: list[str]         # aspects neither stance addressed adequately
    confidence: float
```

`abstain` is the judge declining to pick — used when both positions are well-argued but the question requires information beyond the supplied evidence (escalation signal).

### Domain selection is an opt-in, deferred decision

This ADR does not enable debate anywhere. Skills, agents, or grounding nodes opt in by configuration:

```yaml
# ops/config/debate_enrolment.yaml — empty at launch
enrolments: []
```

A new enrolment is a separate ADR amendment per skill (e.g., "ADR-0054.1: Enable debate for `explain_service_with_safety`"). Each enrolment must supply: domain rationale, baseline single-pass quality metric, expected debate-mode quality lift, eval set, cost-cap. The two-stance + two-round + judge config is the default; enrolments may override.

This separation is deliberate. The mechanism is general enough to apply to procedure safety, refund/dispute decisions, ambiguous availability resolution, multi-locale answer reconciliation, even router decisions in edge cases. Picking *where* to enable it is a calibration call that needs production data, not paper analysis.

### Hard caps and budget protection

- **Stances**: default 2, max 4. More stances ≠ better — past 3 the marginal voice usually parrots one of the others.
- **Rounds**: default 2, max 3. Diminishing returns past round 2 in published benchmarks.
- **Wall-clock**: per-debate budget supplied by caller. Framework enforces with `asyncio.timeout`.
- **Token budget**: per-debate cap supplied by caller. Framework tracks via `CostTracker` ([ADR-0024](0024-multi-provider-chat-model-router.md)) and aborts mid-round if exceeded.
- **Recursion**: a debate cannot invoke another debate. Enforced at construction.

### Observability

- `ai_debate_invocation_total{caller, n_stances, n_rounds, verdict}` — counter.
- `ai_debate_duration_seconds{caller}` — histogram.
- `ai_debate_token_cost_usd_total{caller}` — counter (via CostTracker).
- `ai_debate_no_consensus_total{caller, reason}` — counter; `reason ∈ {budget_exhausted, judge_abstain, parser_error}`.
- `ai_debate_round_disagreement_score` — distribution of cosine distance between opposing positions per round; convergence (decreasing distance) is the healthy pattern.
- Langfuse: each debate is a parent generation; each round's stance position is a child; the judge is the final child. Round-by-round prompt + output preserved for replay.

### Eval discipline

A skill or node enrolling debate must ship:

1. Baseline labelled set scored against single-pass synthesis.
2. Same set scored against debate mode.
3. Pass criterion: debate mode outperforms baseline on the target metric by ≥ 5pp **and** does not regress > 2pp on any safety metric **and** stays inside the cost-cap.

Below threshold → enrolment rejected, debate not enabled. Standard [ADR-0040](0040-fine-tuning-strategy.md) eval-harness reuse.

### Failure posture

- Stance agent times out → judge sees the round with that stance missing; judge may emit `no_consensus` or abstain.
- Judge times out → fallback verdict `no_consensus`, caller routes to single-pass synthesis or grounding_fallback per its own policy.
- Parser error on any structured output → retry once on that node; second failure aborts debate with `no_consensus`.

Debate is auxiliary: the caller always has a non-debate fallback path. [ADR-0006](0006-fail-open-for-auxiliary-systems.md) discipline applies.

## Consequences

**Easier:**
- Single, reviewed, observable mechanism ready when a domain proves to need it.
- Calibration is per-domain rather than re-implementing the loop.
- Replayable traces — a contested verdict can be inspected round-by-round.

**Harder:**
- Cost-per-debate is roughly N×R model calls + 1 judge call — on a 2×2 default with cheap stance models and a Sonnet judge, ~5× the cost of a single-pass synthesis. Budget caps + per-skill eval gate prevent this from being a quiet drift.
- Wall-clock latency: even with parallel within-round execution, two rounds add ~3-5 seconds to user-facing path. Suitable for non-realtime or asynchronous flows; realtime use cases need lower stance/judge tier or fewer rounds.
- Adding a domain is a deliberate amendment, not a flag flip — slower to enable, but that is by design.

## Alternatives considered

### Generalised tree-of-thoughts in the Synthesis Agent

Single agent expanding multiple branches, then self-selecting. Cheaper than debate but loses the "different prompts, different stances" pressure that gives debate its quality lift. **Deferred** as a complementary technique inside the Synthesis Agent for non-debate queries.

### Single agent with self-critique loop

We already have one (Self-RAG critic, [ADR-0050](0050-self-rag-critic-loop.md)). It's a different shape — same agent, looking at its own output, deciding to retry with a reformulated query. Useful for retrieval misses; insufficient for genuinely ambiguous decisions where the model anchors. Complementary, not a substitute.

### N-best reranking via a single judge

Generate K candidate answers from one agent at varied temperatures, judge picks the best. Cheaper, simpler. Lacks the *pushback* property — no candidate ever has to defend itself against an opposing argument. **Considered as a future addition for low-stakes intents**, not as a debate substitute.

### Adopt CrewAI / AutoGen for the debate orchestration

Both ecosystems have native multi-agent collaboration patterns. We choose to build on LangGraph rather than introduce a parallel orchestration framework — see [ADR-0055](0055-no-crewai-no-autogen.md) for the full rationale.

### Always-on debate for safety-critical answers

Tempting. But "safety-critical" is itself a classification we don't yet have calibrated metrics for, and turning on debate for an over-broad set of intents would burn cost-budget at launch on queries where the single-pass + Safety-Reviewer path is already correct. Domain selection stays opt-in and metric-driven.
