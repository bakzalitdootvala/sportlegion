# 0050. Self-RAG critic loop with query reformulation

- **Status:** Proposed
- **Date:** 2026-04-22
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-22 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The baseline RAG pipeline in [ADR-0016](0016-rag-as-langgraph-stategraph.md) and the multi-agent decomposition in [ADR-0028](0028-multi-agent-role-decomposition.md) give us this shape:

```
Retrieval Agent → grounding_check → (top-1 < 0.5) → grounding_fallback canned response
```

In the baseline, any query that doesn't hit a well-scoring document just gets the "I don't have precise info on that" canned response. That's fine as a floor, but it leaves a lot of common failure modes on the table:

- User's query is vague ("запиши меня на тренировку"). A reformulation — "services: workout for women; location: nearest by user profile; time: next available slot" — would retrieve perfectly.
- User writes in Russian; the best-matching doc is indexed in French (one of the gyms is in Paris). A re-query with the right `locale` filter would find it.
- User typos or uses slang ("трениовка" instead of "тренировка"). A cheap canonicalisation step would recover.
- Query matches a doc but for the wrong `location_id`. A filter adjustment would fix it.

The Self-RAG paper (Asai et al., 2024, *Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection*, arXiv:2310.11511) formalises this as a **critic** that inspects retrieved evidence and decides whether to proceed, reformulate, or give up. The pattern is general enough to lift without adopting the full Self-RAG training recipe.

This ADR adds a **critic step as an extension of the existing Retrieval Agent**, not as a fourth agent. Rationale: another agent would mean another role, another eval set, another prompt, another slot in the observability dashboard. The logic here is narrow (one decision, bounded branches) and fits naturally in the retrieval subgraph.

## Decision

### Critic node inside the Retrieval Agent subgraph

The RAG flow becomes:

```
Retrieval (Qdrant)
  → reranker (ADR-0043)
  → grounding_check
      ├─ proceed  → EvidenceBundle → Synthesis Agent
      └─ critic   → RetrievalCritique
                    ├─ reformulate_query    → loop back to Retrieval
                    ├─ adjust_filter        → loop back to Retrieval with new filter
                    └─ give_up              → grounding_fallback
```

The critic is invoked **only** when `grounding_check` fails (top-1 score < 0.5 OR fewer than 2 docs above 0.3). Passing queries go straight through. No extra latency on the happy path.

### RetrievalCritique schema (structured output per ADR-0025)

```python
class RetrievalCritique(BaseModel):
    verdict: Literal["reformulate_query", "adjust_filter", "give_up"]
    reason: str  # short; used for metrics labelling, max 120 chars
    reformulated_query: str | None  # populated iff verdict == "reformulate_query"
    adjusted_filter: dict[str, str] | None  # populated iff verdict == "adjust_filter"
    missing_aspect: Literal[
        "vague_query", "wrong_locale", "wrong_location", "typo_or_slang",
        "no_coverage", "off_topic"
    ]
```

The `missing_aspect` enum is closed — a new category requires an ADR amendment, so the metric cardinality stays bounded and meaningful.

### Model and prompt

- Critic runs on the cheapest capable model in the router matrix ([ADR-0024](0024-multi-provider-chat-model-router.md)) — typically `claude-haiku-4-5` or `gemini-3.6-flash`. Picking it is the router's call.
- Prompt: `sportlegion_ai/prompts/nodes/query_reformulator.md` ([ADR-0048](0048-prompt-versioning-and-lifecycle.md)), with variables: `original_query`, `retrieved_docs_summary` (top-3 titles + scores), `locale`, `available_locales`, `user_location_id`.

### Hard loop cap

- Maximum **2** reformulation/filter-adjust attempts per user query. Third miss → `give_up` → `grounding_fallback`.
- Cap is enforced in LangGraph state (`critique_attempts: int`) and asserted in the edge condition. No prompt can override it.
- Rationale: diminishing returns past 2 attempts; token cost explosion; latency explosion; the adversarial case of a prompt-injection-style query that tricks the critic into infinite re-retrieval. Same cap style as safety-reviewer retries in [ADR-0028](0028-multi-agent-role-decomposition.md).

### Cost and latency budget

- Each critique cycle: 1 critic LLM call (~200 tokens in, ~100 tokens out) + 1 extra Retrieval round + 1 extra rerank call.
- Estimated incremental cost on a Haiku-class model: ~$0.0001 per critique cycle on Launch scale ([ADR-0033](0033-cost-model-methodology.md) unit economics).
- Latency budget: +500ms per cycle (Retrieval 150ms + rerank 200ms + critic 150ms). User-facing total budget remains under [ADR-0032](0032-slo-and-error-budget-policy.md) SLOs for AI response even after 2 critiques.
- Expected invocation rate: 10-20% of queries trigger at least one critique based on industry baselines for similar corpora. To be validated empirically once traffic lands.

### Deduplication / loop detection

Beyond the hard cap, the critic must not loop on the same reformulation twice:

- State stores `attempted_queries: list[str]` (lowercased, whitespace-collapsed).
- If the critic proposes a `reformulated_query` already in `attempted_queries`, the edge condition forces `give_up` regardless of attempt count.
- If the critic proposes a filter that was already tried, same logic.

Cheap defence against the critic getting stuck in a local minimum.

### Cold-start policy

For the first 30 days after launch, the critic is behind a feature flag (`ai.self_rag_critic.enabled`, [ADR-0034](0034-feature-flags-progressive-delivery.md)) set to **off**. Reasons:

- Need baseline retrieval-quality metrics from production to decide if the critic is worth the added cost.
- Eval set for the critic needs real-world miss patterns as seed cases, which we don't have pre-launch.

After 30 days: enable at 10% traffic, measure impact on `grounding_fallback` rate and user-facing quality, progressive rollout.

### Observability

- `ai_retrieval_critique_total{verdict, missing_aspect, attempt_number}` — counter. Drives the dashboard "what are we reformulating, why, how often."
- `ai_retrieval_critique_recovery_total{outcome}` — `recovered` (next retrieval passed), `gave_up`, `looped` (cap hit). Ratio of `recovered` / total is the critic's ROI metric.
- `ai_retrieval_critique_duration_seconds` — histogram of total critique-cycle wall time.
- Langfuse: each critique cycle is a nested generation under the root trace, labelled with `critique_attempt=N`. Replayable.
- Cost: the additional LLM calls are already covered by [ADR-0033](0033-cost-model-methodology.md) `llm_cost_usd_total` broken out by `logical_name="retrieval_critic"`.

### Eval

Critic has its own eval set in `sportlegion_ai/eval/nodes/query_reformulator/` (seeded with 50+ labelled retrieval-miss cases, target 200+ before flag-on). Eval harness per [ADR-0040](0040-fine-tuning-strategy.md). Passing criteria:

- Verdict accuracy ≥ 0.85 on labelled set.
- Reformulated-query recovery rate ≥ 0.40 (labelled gold answer retrieves in top-5 after reformulation).
- No case where the critic recommends `reformulate_query` on an off-topic query (should be `give_up` with `missing_aspect=off_topic`).

### Safety interaction

- The critic does **not** see the Synthesis Agent's output. It lives in the retrieval subgraph only. No feedback from downstream safety or grounding checks on the generated answer re-enters the critic — that would create a two-level loop we explicitly don't want.
- The Safety Agent ([ADR-0028](0028-multi-agent-role-decomposition.md)) retry loop is orthogonal and runs after synthesis. Two independent bounded loops, not one compound loop.

## Consequences

**Easier:**
- Noticeable quality win on vague / multilingual / typo queries without resorting to a full agentic tool-use loop.
- Observable: we know exactly what categories of miss the critic is catching.
- Bounded and predictable cost: max 2 extra cycles per query.

**Harder:**
- Extra latency on the 10-20% of queries that trigger the critic (~+500ms per cycle, up to +1s total).
- Extra prompt to maintain, extra eval set, one more failure mode (critic infinite-loop caught by cap + dedup).
- Risk of the critic making things worse (over-reformulating a perfectly good query). Feature-flag-gated rollout and recovery-rate metric keep this honest.

## Alternatives considered

### Deeper loops (3+ attempts)

Asai et al. report diminishing returns past 2-3. Our cap is conservative. **Rejected as default**, left as a tunable config value that would require an ADR amendment to change.

### Separate critic agent (fourth role)

Cleaner role separation on paper. In practice: another prompt, another eval gate, another Langfuse role, another budget line. The critic is narrow enough to live as a Retrieval-Agent extension. **Rejected.**

### HyDE (Hypothetical Document Embeddings)

Generate a hypothetical answer, embed that, retrieve against it. Complementary to reformulation, not a substitute — HyDE helps when the query is well-formed but semantically distant from the corpus; reformulation helps when the query is ill-formed. **Deferred**; noted here as a future extension that could sit in parallel to the critic.

### Full agentic loop (tool-using retrieval agent)

Give the agent free rein: call retrieval, decide if it's enough, call retrieval again with different params, call another tool, etc. Unbounded. Incompatible with [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) posture and [ADR-0029](0029-ai-security-posture.md) injection defences. **Rejected.**

### Always retrieve with both original + reformulated query (no critic)

Cheaper per successful recovery (no critic call) but pays the extra retrieval cost on **every** query, even the 80-90% that don't need it. Critic-gated reformulation is cheaper in aggregate. **Rejected.**

### Implement full Self-RAG including the training recipe

The paper uses trained "reflection tokens" on the generator model. Out of scope here: we don't train the base generator, and the pattern without trained tokens still captures ~70% of the quality win. **Rejected.**
