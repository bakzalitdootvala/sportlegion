# 0022. LangChain + LangGraph: role split across the AI stack

- **Status:** Proposed
- **Date:** 2026-04-11
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-11 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Both `langchain` and `langgraph` are pulled as dependencies for the AI service (see [pyproject.toml](../../pyproject.toml) `[project.optional-dependencies] ai`). To a reader new to the LLM ecosystem this looks redundant — are they not competitors? They are not. LangChain Inc. ships both, and they occupy different layers of the same architecture. Writing this down is cheap; letting a future contributor re-discover the boundary by trial and error is not.

Langfuse (also in the stack) adds a third concern — LLM-specific observability (full prompt, full response, token counts, cost) that sits alongside the general OpenTelemetry trail (ADR-0018), not underneath it.

## Decision

Each library owns one layer of the AI service; roles do not bleed across.

- **LangChain** owns primitives — the smallest reusable pieces that map to "one thing the LLM does":
  - Model adapters (`ChatOpenAI`, `ChatAnthropic`, `ChatGoogleGenerativeAI`), called through a common `BaseChatModel` interface (see ADR-0024).
  - Prompt construction (`ChatPromptTemplate` with parameterised user input — the primary defence against prompt injection per ADR-0016).
  - Structured output (`.with_structured_output(PydanticModel)`, per ADR-0025).
  - Retrievers — the Qdrant integration via `langchain-qdrant`.
  - Text splitters (`RecursiveCharacterTextSplitter`) for the ingestion pipeline.
  - Tool binding (`model.bind_tools([...])`) for function/tool calling.

- **LangGraph** owns orchestration — how the primitives are connected into a flow with observable control:
  - `StateGraph` with a typed state object passed between nodes.
  - Conditional edges (the "off_topic → canned_reply" and "low_confidence → grounding_fallback" branches from ADR-0016).
  - Persistence / checkpointing, should any flow need resumability.

- **Langfuse** owns LLM observability — per-generation detail no other tool captures:
  - Full prompt and response, token counts, cost, model parameters per call.
  - Correlated with OpenTelemetry through a shared `trace_id` so Jaeger (which node ran how long) and Langfuse (what exactly the LLM saw and returned) are navigable from one click.

### The rule that keeps this clean

A LangGraph node function does one thing: it takes state, makes a single primary LLM call (or vector-store call), updates state, and returns it. If a node is calling more than two or three LangChain abstractions, split it; that is a sign the orchestration is leaking into the primitive layer.

## Consequences

**Easier:**

- A new contributor has a two-line mental model for the AI stack: LangChain for building blocks, LangGraph for the graph, Langfuse for "what exactly did we pay for".
- Swapping providers is a change in the LangChain layer (new `BaseChatModel` implementation); the graph does not notice.
- Observability is three signals correlated on one `trace_id`, not three parallel debugging modes.

**Harder:**

- Three packages share a release train that has historically moved fast. Minor upgrades are expected to occasionally require small code fixes; this is a known cost, not a surprise.
- `LangGraph` is newer than `LangChain` and its APIs are still crystallising. A deprecation in the next six months is plausible and is accepted as part of the tooling choice.
- "Where does this code belong?" needs active judgement during review — a helper that crosses primitives and orchestration should be rejected and split.

## Alternatives considered

### LangChain-only (LCEL chains, no LangGraph)

LangChain's own expression language supports chaining and even some branching. For a linear RAG pipeline it is sufficient; for the seven-node, conditional, moderation-gated graph of ADR-0016 it hides control flow inside implicit library internals, which is exactly the failure mode LangGraph was introduced to fix.

### Raw OpenAI / provider SDKs + custom orchestration

Possible, and appropriate for a bot with a single two-node pipeline. For our graph it would mean reimplementing prompt parameterisation, structured output extraction, retriever abstractions, text splitting, and provider fallback — each a known-solved problem. Rejected as effort without differentiation.

### Competing primitive libraries (Haystack, LlamaIndex, Instructor)

Each is viable; each would force a second ecosystem of integrations alongside what we already have in LangChain. The value of picking one stack and staying inside it outweighs the marginal feature gains of individual alternatives.
