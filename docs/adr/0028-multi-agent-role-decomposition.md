# 0028. Multi-agent role decomposition: Retrieval / Synthesis / Safety

- **Status:** Proposed
- **Date:** 2026-04-15
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-15 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0016](0016-rag-as-langgraph-stategraph.md) describes the RAG pipeline as a LangGraph `StateGraph` with seven specialised nodes. Each node has a single responsibility. In a soft sense, that already is a multi-agent system: different nodes use different prompts, produce different structured outputs, and can run on different models.

The question this ADR answers: do we formalise that split further? Specifically, do we carve out three named agents — each with its own persona, its own system prompt, its own model choice, and its own output schema — as the canonical shape of the pipeline? Or do we keep the node-as-function style and let the individual node implementations drift towards whatever each one happens to need?

The argument for formalisation is accountability. An "agent" with a named persona, a crisp interface, and a dedicated prompt is a testable unit. You can swap its model, you can A/B its prompt, you can measure its accuracy independently. You can tell, from a failed answer, *which agent* failed. A loose collection of nodes does not give you that — debugging devolves to reading the whole graph's trace and guessing which step went wrong.

The argument against is cost: three agents mean at least three LLM calls per user query (four with the router from [ADR-0024](0024-multi-provider-chat-model-router.md)). Latency roughly triples; cost scales with how expensive each agent's chosen model is.

For a sport-and-wellness assistant whose failure modes include "bad medical-adjacent answer", the accountability win outweighs the latency cost. This ADR formalises three agents.

## Decision

### Three canonical agents

**Retrieval Agent.**
Persona: "I find facts. I do not generate prose for the user. I search the catalogue, call tools, and return a structured bundle of evidence with a self-assessed coverage score."

- Model: cheap (Gemini 3.6 Flash / DeepSeek V4-Flash / `gpt-5.6-luna`), routed by [ADR-0024](0024-multi-provider-chat-model-router.md).
- Tools: the full read-only toolset from [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) plus the Qdrant retriever.
- Output schema:

  ```python
  class RetrievedChunk(BaseModel):
      doc_slug: str
      version: int
      chunk_index: int
      text: str
      similarity: float
      metadata: dict[str, Any]

  class ToolInvocation(BaseModel):
      tool_name: str
      arguments: dict[str, Any]
      result: Any  # tool-specific, bounded to 4 KB (ADR-0026)
      latency_ms: int

  class EvidenceBundle(BaseModel):
      query: str
      intent: IntentCategory
      locale: str
      chunks: list[RetrievedChunk]
      tool_results: list[ToolInvocation]
      coverage_confidence: float  # 0..1, self-assessed
      uncovered_aspects: list[str]  # what the agent would have liked to retrieve but did not
  ```

**Synthesis Agent.**
Persona: "I write the answer. I use only facts from the `EvidenceBundle`. If a claim is not in the bundle, I do not make it; instead I name the gap. I write in the user's locale and in the tone set by the system prompt."

- Model: per-query decision from the `model_router` — Claude for `contraindications` / `session_prep` (safety-reasoning strength); Gemini or DeepSeek for routine FAQ.
- Tools: none. Synthesis does not retrieve; it composes.
- Output schema:

  ```python
  class DraftAnswer(BaseModel):
      answer_text: str                       # user-facing prose in state['locale']
      citations: list[SourceRef]             # references to chunks and tool invocations in EvidenceBundle
      uncovered_claims: list[str]            # claims attempted but not backed — surfaced for Safety Agent
      locale: str
  ```

**Safety Reviewer Agent.**
Persona: "I check whether the draft answer meets safety rules. I require disclaimers for health-adjacent topics. I block PII leakage, secret leakage, and off-topic content. I approve or reject, and if I reject I name the revisions needed."

- Model: Claude (Sonnet 5) consistently. Safety-adjacent reasoning is Claude's strong suit and reviewer *consistency* matters more than reviewer *cost*. The reviewer does not get routed by the model router; its provider is pinned.
- Tools: OpenAI Moderation API, a PII/secret-pattern scanner (regex catalogue reused from [ADR-0012](0012-log-payload-sanitisation.md)).
- Output schema:

  ```python
  class SafetyVerdict(BaseModel):
      approved: bool
      required_disclaimers: list[DisclaimerCategory]   # e.g., [CONTRAINDICATIONS, SPECIALIST_CONSULT]
      revision_requests: list[str]                     # empty if approved; else specific instructions
      blocked_reason: BlockedReason | None             # for approved=False cases that cannot be revised
  ```

### Graph state

LangGraph state is a single typed object threaded through the nodes:

```python
class AgentState(TypedDict):
    query: str
    locale: str
    intent: IntentCategory                  # set by intent_router
    router_decision: RouterDecision         # set by model_router
    evidence: EvidenceBundle | None         # set by retrieval_agent
    draft: DraftAnswer | None               # set by synthesis_agent
    verdict: SafetyVerdict | None           # set by safety_agent
    retry_count: int                        # for the synthesis ↔ safety revision loop
    final_envelope: AnswerEnvelope | None   # set by respond node
```

Every agent takes `AgentState` in, mutates its own slice, and returns the updated state. Agents never mutate slices owned by other agents.

### Graph shape

```
intent_router ──► model_router ──► retrieval_agent ──► synthesis_agent ──► safety_agent
                                                              ▲                   │
                                                              │                   │
                                                              └── revise ─────────┘
                                                                  (up to 2 retries,
                                                                   with verdict.revision_requests
                                                                   injected into synthesis prompt)
                                                                                  │
                                                                                  ▼
                                                                            respond ──► AnswerEnvelope
```

- On `verdict.approved == True`: `respond` node assembles `AnswerEnvelope` from `draft.answer_text`, `draft.citations`, and `verdict.required_disclaimers`.
- On `verdict.approved == False` with `revision_requests`: the graph loops back to `synthesis_agent` with the prior draft and the requests in the prompt. Max 2 retries.
- On retry exhaustion, or `verdict.blocked_reason` set: `respond` returns a canned fallback with the categorical explanation. No infinite loops.

### Why three and not two, not four

- **Two** (Retrieval + Synthesis, no Safety) is the simple pattern, and wrong for this domain. Health-adjacent answers without an independent reviewer is exactly the failure mode [ADR-0021](0021-compliance-posture.md) and [DESIGN §AI safety](../DESIGN.md) treat as non-negotiable.
- **Four+** (adding a Persona Agent, a Formatting Agent, a Meta-Reviewer) is over-decomposition. Each additional agent buys marginal specialisation at linear cost. Three is the smallest set that covers the functional split: "find facts", "write answer", "check answer".
- A **Supervisor** agent orchestrating workers (the classic LangGraph pattern) is overkill for three agents whose order is fixed. The graph edges express the orchestration directly.

### Prompt ownership

Each agent's system prompt is its own artifact in `sportlegion_ai/agents/<agent>/system.md`, versioned in git. The prompt is *part of the agent's identity*, not boilerplate shared across nodes. Edits go through code review.

### Observability

Per-agent panels in Grafana:

- Latency per agent (`llm_call_latency_seconds{agent}`).
- Cost per agent (`llm_cost_usd_total{agent, provider, model}`).
- Failure rate per agent (`agent_error_total{agent, error_type}`).
- Safety rejection rate (`safety_rejection_total{category}`) — a leading indicator for corpus or prompt problems.
- Revision-retry distribution — `safety_revision_retries` histogram. A rising mean means the Synthesis Agent is routinely needing correction.

Every agent's structured output is logged to Langfuse as its own generation, correlated through the shared `trace_id`.

## Consequences

**Easier:**

- Each agent's prompt is small and focused — hundreds of tokens, not thousands.
- Different models for different roles, chosen explicitly by cost/capability profile.
- Safety becomes a first-class, testable concern. Red-team test cases target the Safety Reviewer directly.
- Debugging a bad answer: the trace points to which agent produced the problem. Retrieval gap? Synthesis hallucination? Safety over-restriction?
- Per-agent metrics turn LLM quality into an observable signal, not a subjective judgement.

**Harder:**

- Three (often four, counting the router) LLM calls per user query. Latency is roughly 2–3× a single-call baseline; cost is roughly 2–4× before prompt caching amortises the static portion.
- State object carries a larger payload; checkpointing and log sampling need to bound what is persisted.
- The synthesis ↔ safety loop must be bounded (`retry_count`) to prevent ping-pong.
- Adding a new agent is a non-trivial change — new prompt, new schema, new tests, new panel. The temptation to add "just one more agent" has to be resisted.

## Alternatives considered

### Single "do everything" agent

One LLM call, one prompt that tries to retrieve, synthesise, and self-check. Simpler, cheaper, much worse at each role — and completely loses the "which step failed" debugging axis. Rejected for a safety-sensitive domain.

### Two-agent (Retrieval + Synthesis, no dedicated Safety)

Adequate for general Q&A. Insufficient for a domain where a confident wrong answer about contraindications is a real incident. The Safety Agent is the load-bearing addition.

### Four+ agents (Persona, Formatting, Final Reviewer)

Each additional agent is another prompt, another schema, another latency hop. Three covers the functional split; more is decoration.

### Supervisor/worker pattern

A supervisor agent dispatches to workers and aggregates results. Appropriate when the worker set is variable (which tool to use, which expert to consult). Our three agents run in a fixed order with a bounded retry loop; LangGraph edges express this more directly than a supervisor indirection.

### Multi-agent but with all three on the same model

A defensible simplification — one provider, one credential, same costs. Loses the "right tool for right job" benefit that [ADR-0024](0024-multi-provider-chat-model-router.md) was introduced for: the Synthesis Agent wants provider variety by intent; the Safety Agent wants consistency on Claude. Pinning the Safety Agent's provider while routing the Synthesis Agent's is the intentional split.
