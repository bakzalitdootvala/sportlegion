# 0043. Reranker: Cohere Rerank API primary, self-hosted BGE-reranker fallback

- **Status:** Proposed
- **Date:** 2026-04-21
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-21 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0016](0016-rag-as-langgraph-stategraph.md) describes the RAG pipeline as a LangGraph `StateGraph` with a dedicated **reranker** node between retrieval and moderation. The ADR specifies *what* the node does — *"cross-encoder rerank of the top-k retrievals, producing a confidence score. Low confidence routes to a grounding-fallback node"* — but leaves the *which implementation* open. This ADR concretises that choice.

Reranking matters because vector similarity (Qdrant's cosine / dot-product over embeddings) is a coarse relevance signal. It captures topical similarity well but misses subtle relevance cues — "workout price" retrieves chunks about workout procedures, not specifically about pricing. A cross-encoder reranker scores the query against each candidate chunk *together* in the same forward pass, producing a relevance signal calibrated for the specific query rather than for the embedding space in general. Typical improvement: top-1 and top-5 retrieval accuracy jump 10–25% on domain-specific corpora.

Options:

| Engine | Mode | Latency | Accuracy | Multi-locale | Cost |
| --- | --- | --- | --- | --- | --- |
| **Cohere Rerank API** (`rerank-multilingual-v3.0`) | Managed | ~100–150 ms | Industry-leading | Yes, covers en/fr/de/it/hi/ru | $1 per 1000 searches |
| **Voyage AI Rerank** | Managed | ~150 ms | Competitive | Yes | Similar pricing |
| **Jina Reranker** | Managed or self-host | ~150 ms managed | Competitive | Yes | Similar pricing |
| **BGE-reranker-v2-m3** (BAAI) | Self-hosted | ~80 ms GPU / ~500 ms CPU | Near-SOTA open-source | Yes | Compute only |
| **Prompt-based rerank via LLM** | Managed via any provider | 500-2000 ms | Variable, token-expensive | Yes | High |

At our Launch-scale volume ([docs/cost-model.md](../cost-model.md)) of roughly 10 000 AI queries per month, each triggering one rerank, the Cohere cost is approximately **$10 per month** — a rounding error against the blended LLM spend. Cohere's latency (~100 ms in the median) fits comfortably in a pipeline whose end-to-end p99 target is 5 seconds ([ADR-0032](0032-slo-and-error-budget-policy.md) AI assistant SLO).

## Decision

### Primary: Cohere Rerank API

- **Model**: `rerank-multilingual-v3.0`. Covers all SportLegion locales (`en-US`, `fr-FR`, `de-DE`, `it-IT`, `hi-IN`, `ru-RU`) without per-locale model switching.
- **Integration**: via `langchain-cohere` (`CohereRerank` retriever wrapper), consumed by the reranker node in the LangGraph pipeline ([ADR-0016](0016-rag-as-langgraph-stategraph.md)).
- **Parameters**:
  - Top-K retrieval from Qdrant: **20 chunks**.
  - Top-N post-rerank: **5 chunks** passed to the Synthesis Agent ([ADR-0028](0028-multi-agent-role-decomposition.md)).
  - `return_documents=false` to minimise network payload — we already have the documents locally from Qdrant.
- **Timeout**: 300 ms hard cap on the Cohere call. Exceeding the cap flips the circuit per fallback below.

### Fallback: self-hosted BGE-reranker-v2-m3

- **Model**: `BAAI/bge-reranker-v2-m3` — multilingual, fits our locale coverage, near-SOTA on open-source benchmarks.
- **Deployment**: exposed as an internal HTTP service on each application host (a small FastAPI wrapper around `FlagEmbedding.FlagReranker`). No GPU required for our volume — CPU inference at ~500 ms per batch of 20 is acceptable for a fallback path where degraded latency is the trade-off for availability.
- **Invariant**: the BGE wrapper is kept *always warm* on every host — so a fallback path is instant, not a cold-start surprise.

### Circuit-breaker routing

`pybreaker` wraps the Cohere call per [ADR-0006](0006-fail-open-for-auxiliary-systems.md) auxiliary-system contract:

- **5 consecutive failures** (network errors, 5xx, timeout) → circuit opens. Fallback BGE takes over.
- **60-second half-open probe** — a successful BGE run does not close the Cohere circuit; only a successful Cohere probe does.
- On **both Cohere and BGE failing** (Cohere circuit open + BGE HTTP error): the pipeline falls through to the graph's existing `grounding_fallback` node from [ADR-0016](0016-rag-as-langgraph-stategraph.md) — the Synthesis Agent never runs, the user gets the canned "I don't have precise information, please consult a specialist" response.

### Grounding-check threshold

The reranker produces a relevance score in `[0, 1]`. The `grounding_check` node ([ADR-0016](0016-rag-as-langgraph-stategraph.md)) consumes it:

- **Top-1 score ≥ 0.5** → the retrieved context is relevant enough; proceed to synthesis.
- **Top-1 score < 0.5** → insufficient grounding; route to `grounding_fallback`.

Threshold is calibrated from initial corpus testing; stored in `ops/config/rag_thresholds.yaml` and revisable via the evaluation suite ([ADR-0040](0040-fine-tuning-strategy.md) regression-set discipline — same eval-gate pattern applies when adjusting thresholds).

The 0.5 threshold is different from the fallback in [ADR-0016](0016-rag-as-langgraph-stategraph.md)'s original draft (which mentioned "low confidence"); this ADR names the number.

### Observability

- `reranker_latency_seconds{engine}` — histogram for Cohere vs BGE.
- `reranker_fallback_total{reason}` — counter; reason is `cohere_circuit_open`, `cohere_timeout`, `cohere_http_error`.
- `reranker_score_distribution` — histogram of top-1 scores. Drift in distribution (skew downward on a stable corpus) is a signal that embedding quality or retrieval is regressing.
- `reranker_cost_usd_total{provider}` via [ADR-0033](0033-cost-model-methodology.md) `CostTracker`.

### Integration with existing ADRs

- [ADR-0016](0016-rag-as-langgraph-stategraph.md) reranker node is the consumer of this decision. That ADR's narrative of "cross-encoder rerank" is satisfied; no textual update to 0016 is needed beyond this ADR's existence as a referenced dependency.
- [ADR-0024](0024-multi-provider-chat-model-router.md) ModelRouter and this reranker are independent concerns — routing picks the Synthesis Agent's LLM; reranking happens before synthesis. They don't interact.
- [ADR-0029](0029-ai-security-posture.md) T2 (indirect prompt injection via retrieved chunks): rerank does not mitigate this on its own, but the top-5 filter reduces the blast radius — if a poisoned chunk was retrieved at rank 14, it no longer reaches the Synthesis Agent. Defence-in-depth alongside moderation.

## Consequences

**Easier:**

- Concrete implementation answer to the open question in [ADR-0016](0016-rag-as-langgraph-stategraph.md).
- Retrieval quality improves noticeably at rank 1 / rank 5 against an embedding-only retrieval.
- Multi-locale coverage in one API call rather than per-locale model switching.
- Cost is predictable and small at MVP volumes.
- Fallback posture is documented and always-warm; a Cohere outage degrades latency, not availability.

**Harder:**

- One more external vendor (Cohere) with one more API key to rotate ([ADR-0038](0038-secrets-rotation-policy.md)), one more bill to track, one more circuit to monitor.
- BGE fallback is an internal HTTP service per host — deployment, health-checks, model-file distribution all need attention. The "always warm" invariant requires ops discipline.
- Threshold calibration (0.5 for grounding) is currently a guess; first real traffic will invalidate it. The evaluation-suite pattern gives us a way to adjust safely.
- Cohere's pricing may change; our $10/mo number is current as of writing, not a contract.

## Alternatives considered

### Cohere only (no self-hosted fallback)

Simpler deployment. Fails the [ADR-0006](0006-fail-open-for-auxiliary-systems.md) auxiliary-system contract: a Cohere outage becomes a total retrieval failure (no reranker means no confidence signal means always-fall-through to grounding-fallback, which the user experiences as "the assistant doesn't know anything today"). The always-warm BGE avoids that outcome.

### Self-hosted BGE only (no Cohere)

Zero marginal API cost. Slower inference without GPU; at scale a GPU is warranted, which is new infrastructure. Quality on our multi-locale corpus would be acceptable but below Cohere on several axes. Rejected because the $10/mo at MVP volumes isn't the deciding factor; quality is.

### LLM-as-reranker (prompt-based scoring via the router's model)

"Ask the model to rank these 20 chunks." Works in research, lousy in production: token cost scales with chunk count × chunk size, latency is measured in full seconds, scores drift across prompt versions. Leaves the principled cross-encoder space for the ad-hoc prompt space. Rejected.

### Voyage AI Rerank instead of Cohere

Voyage's quality is competitive; pricing comparable; latency similar. Cohere wins on broader LangChain integration maturity and on multilingual-v3.0 coverage being a single model across our four locales. A Voyage swap is a one-line configuration change should Cohere pricing move unfavourably — this ADR's architecture does not lock in the vendor deeper than the factory pattern allows.

### Skip reranking entirely (embedding-only retrieval)

Saves the cost and the operational surface. Accepts materially worse top-K relevance on domain-specific queries. Rejected — reranking is one of the cheapest quality levers in modern RAG; skipping it would undermine the "grounded answer" promise at the core of [ADR-0016](0016-rag-as-langgraph-stategraph.md).
