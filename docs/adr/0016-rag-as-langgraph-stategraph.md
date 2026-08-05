# 0016. RAG pipeline as an explicit LangGraph StateGraph

- **Status:** Proposed
- **Date:** 2026-04-08
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-08 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The AI assistant answers questions about services: what a procedure involves, how to prepare, what the contraindications are, what recovery looks like. The answer has to be grounded in the network's own documentation — a generic LLM reply about "ботулотерапия" is worse than no answer, because it sounds authoritative while being inexact for this particular gym's protocols.

The standard RAG shape (retrieve → generate) is a starting point, not an endpoint. Real questions in this domain need more stages:

- The question might be off-topic or abusive; sending it to the LLM wastes budget and risks bad output.
- Retrieved documents might have low relevance; generating anyway produces a confidently wrong answer.
- A health-related answer needs a "not medical advice" disclaimer; a workout question does not.
- A failed generation should degrade to a canned response, not to a 500.

A chain-of-callbacks style ("retrieve, then rerank, then generate, then post-process") hides this control flow inside implicit library internals. Observability, retries, conditional branching, and testing of individual stages all become friction.

## Decision

The RAG pipeline is an explicit `StateGraph` in LangGraph. Each node is a small, testable function taking a typed state and returning an updated state. Edges make the control flow visible in the code and in the graph visualisation.

### Graph shape

```
┌──────────────┐     off_topic / abuse
│ intent_router│───────────────────────┐
└──────┬───────┘                       │
       │ domain_query                  ▼
       ▼                        ┌─────────────┐
┌──────────────┐                │canned_reply │
│  retriever   │                └──────┬──────┘
└──────┬───────┘                       │
       │                               │
       ▼                               │
┌──────────────┐  low_confidence       │
│  reranker    │─────────────────┐     │
└──────┬───────┘                 │     │
       │                         ▼     │
       │                  ┌───────────┐│
       │                  │grounding  ││
       │                  │ fallback  ││
       │                  └─────┬─────┘│
       ▼                        │      │
┌──────────────┐                │      │
│ moderation_in│                │      │
└──────┬───────┘                │      │
       │                        │      │
       ▼                        │      │
┌──────────────┐                │      │
│  generator   │                │      │
└──────┬───────┘                │      │
       │                        │      │
       ▼                        │      │
┌──────────────┐                │      │
│moderation_out│                │      │
└──────┬───────┘                │      │
       │                        │      │
       ▼                        │      │
┌──────────────┐                │      │
│safety_filter │                │      │
└──────┬───────┘                │      │
       │                        │      │
       ▼                        ▼      ▼
    ┌──────────────────────────────────────┐
    │              respond                 │
    └──────────────────────────────────────┘
```

Each node has one responsibility:

- **`intent_router`** — a cheap model classifies the input into a small enum (`service_info`, `session_prep`, `recovery`, `contraindications`, `pricing`, `off_topic`, `abuse`). `off_topic` and `abuse` short-circuit to the canned-reply node.
- **`retriever`** — Qdrant similarity search over the indexed document corpus, filtered by domain category and locale.
- **`reranker`** — a cross-encoder rerank of the top-k retrievals, producing a `confidence` score. Low confidence routes to a grounding-fallback node.
- **`moderation_in`** — OpenAI Moderation API pre-check on the user input.
- **`generator`** — the expensive LLM call, with a `ChatPromptTemplate` that passes user input as a structured parameter, not string concatenation.
- **`moderation_out`** — Moderation on the generated output.
- **`safety_filter`** — appends required disclaimers for `contraindications` and `session_prep` categories, and enforces source-attribution metadata on every answer.
- **`respond`** — final serialisation into the response schema.

### State

The `RagState` is a Pydantic model:

```python
class RagState(BaseModel):
    question: str
    locale: str
    user_id: UUID | None

    intent: IntentCategory | None = None
    retrieved_docs: list[RetrievedDoc] = []
    confidence: float | None = None
    moderation_pre: ModerationResult | None = None
    generated: str | None = None
    moderation_post: ModerationResult | None = None
    answer: RagAnswer | None = None

    trace_id: str
    errors: list[NodeError] = []
```

Each node reads and updates this model by returning a partial dict. LangGraph handles the merging.

### Observability

Every node is instrumented with:

- An OpenTelemetry span (`ai.<node_name>`), so Jaeger shows which node took how long.
- A Prometheus histogram (`ai_node_duration_seconds{node=...}`).
- A structured log entry on entry and exit, carrying `trace_id` and relevant state fields.
- The full generation (prompt, response, tokens, cost) in Langfuse via the LangChain callback handler.

`trace_id` is the same value across all three (span, Prometheus exemplar, Langfuse trace) so a production investigation moves from a metric spike to the exact prompt with one click.

### Resilience

- **OpenAI calls** (moderation, generation, embedding) run under a `pybreaker` circuit breaker with a per-call timeout (`httpx.Timeout`, 15s for generation, 3s for moderation). On open circuit or timeout, the state transitions to the `canned_reply` node (see ADR-0006 on fail-open).
- **Qdrant retrieval** has its own breaker; a failure skips the retriever and routes to grounding-fallback.
- Caching (see ADR-0008) happens outside the graph — if a normalised question has a cached answer in Redis, the graph is not invoked at all.

### Testing

Each node is a pure function on `RagState`. Unit tests exercise each independently with synthetic state. Integration tests run the full graph against a testcontainer Qdrant and a mocked OpenAI client. A small set of golden-path E2E tests runs against real OpenAI (behind a feature flag, not on every CI run).

## Consequences

**Easier:**

- The control flow is visible, inspectable, and testable. Adding a new stage is a new node plus an edge, not a reshaping of a call chain.
- Failures at any stage degrade gracefully to well-defined fallbacks. A dead Qdrant does not produce a 502; it produces an honest "I don't have specific information" answer.
- LangGraph's visualisation is a real documentation artefact — a reviewer can see the pipeline as a diagram, not reconstruct it from imports.
- The observability story is uniform. Every node emits the same signals; dashboards are by-node and by-intent, not by-ad-hoc-log-line.

**Harder:**

- LangGraph itself is an additional dependency with its own learning curve. The abstraction has cost; for a three-step pipeline (retrieve, generate, respond) it would be over-engineering. The pipeline above has seven stages with conditional branches, which is past the break-even.
- The state object accumulates over the graph run. Large intermediate artefacts (raw retrieved documents) live in memory for the duration of a request; this is acceptable at our request volume but would need streaming at higher throughput.
- Every node has to be defensive about missing upstream state. A unit-testable "retriever succeeded but reranker hasn't run yet" state is a valid test input.

## Alternatives considered

### Simple chain (LangChain Expression Language)

The default LangChain "A | B | C" composition. Concise for a linear pipeline; inadequate for the conditional branches (off-topic, low-confidence) that this pipeline has. A reviewer would end up reading library internals to follow the control flow.

### Imperative Python pipeline

Just call each function in sequence from a handler. Works, is understandable. Loses the per-node observability infrastructure that LangGraph provides for free, and the conditional routing has to be reinvented as `if/else`. The cost of reinvention is roughly equal to the cost of learning LangGraph once.

### LangChain Agent with tool-calling

Delegate the control flow to the LLM itself: give it tools for retrieval, reranking, moderation, and let it orchestrate. Philosophically interesting; practically means the control flow is implicit in the model's reasoning and thus opaque. For a health-adjacent domain where a wrong answer has consequences, explicit is better.

### Non-graph RAG frameworks (LlamaIndex pipelines)

LlamaIndex has its own pipeline abstraction. A reasonable alternative; we prefer LangGraph for Langfuse integration maturity and for the state-machine model which maps cleanly to what the pipeline actually is. Switching would be a two-week rewrite; there is no reason to, and LangGraph's ecosystem is currently broader.
