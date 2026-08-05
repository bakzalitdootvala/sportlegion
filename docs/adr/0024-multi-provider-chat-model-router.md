# 0024. Multi-provider chat model abstraction and routing strategy

- **Status:** Proposed
- **Date:** 2026-04-13
- **Deciders:** @bakzalitdootvala
- **Revision history:**
  - 2026-04-13 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).
  - 2026-08-04 — Decision matrix re-derived against the current model lineup. Long-context routing is now decided on **pricing shape rather than window size**; see §Context and the >200k row of the decision matrix.

## Context

The AI service starts with OpenAI as the only provider. Three forces push against this default:

1. **Cost heterogeneity.** A routine `service_info` question ("what's the duration of a classic training session?") costs the same in tokens as a `contraindications` question, but carries wildly different stakes. Serving both on a single top-tier model burns budget; serving both on a single cheap model risks clinically bad answers.
2. **Capability heterogeneity.** Claude leads on safety-adjacent reasoning; DeepSeek competes aggressively on price for simple retrieval-augmented answers and does so at a flat rate with no context-tier surcharge; the GPT-5.6 family (launched 9 July 2026) spans OpenAI's range in three tiers — Sol at the reasoning ceiling, Terra for balanced production work, Luna for volume — all three at a 1.05M-token window.

   **Context window has stopped being a differentiator.** As of August 2026 Opus 5, Sonnet 5, Gemini 3.1 Pro, Grok 4.3, both DeepSeek V4 tiers and all three GPT-5.6 models sit at 1M or just above. What differentiates now is **how a provider prices the top of that window**, and the three shapes are not equivalent: Gemini Pro charges $4 / $18 above 200k, Grok 4.3 charges $2.50 / $5.00 above 200k, and GPT-5.6 Sol applies its $10 / $45 long-context rate **to the entire request** once input passes 272k — so a 273k-token prompt costs double a 271k one. Claude and DeepSeek price flat across the window. Routing for long context is therefore a pricing decision, not a capability one.
3. **Vendor-risk hedging.** Relying on one provider for a customer-facing feature is a single point of failure. Every major provider has had multi-hour outages in 2024–2026; a second option means degradation rather than outage.

The question is not "should we support multiple providers" — that answer is yes — but "how is the selection made, and by whom". Three shapes exist:

- **Static config per deployment.** One provider for all traffic; change by redeploying.
- **Static config per intent.** Map intent → provider in a config file.
- **Dynamic router.** A per-request decision based on intent plus a few other signals (complexity, context size, user tier).

We want the third, expressed as an explicit, auditable node in the LangGraph pipeline (ADR-0016), not a hidden heuristic.

## Decision

### Provider abstraction

Every chat model is obtained through `ChatModelFactory.get(provider: ProviderName, model: str) -> BaseChatModel`, returning a concrete LangChain chat model. Supported providers and their LangChain packages:

| Provider | LangChain package | Endpoint |
| --- | --- | --- |
| OpenAI | `langchain-openai` | native |
| Anthropic | `langchain-anthropic` | native |
| Google Gemini | `langchain-google-genai` | native |
| DeepSeek | `langchain-openai` | `base_url="https://api.deepseek.com"` |
| xAI (Grok) | `langchain-openai` | `base_url="https://api.x.ai/v1"` |

DeepSeek and xAI reuse `langchain-openai` because they are OpenAI-API-compatible. Two fewer packages to track, one `ChatOpenAI` class for three providers.

Each provider's API key lives in a dedicated env var (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `DEEPSEEK_API_KEY`, `XAI_API_KEY`). The factory fails closed if a requested provider's key is missing — no silent fallback.

### ModelRouter node

A `model_router` LangGraph node runs as the first LLM-calling node in the pipeline (immediately after the cheap rule-based validator, before `intent_router`). It receives the user query, an early intent guess, and a small set of signals (token estimate, user tier). It calls a cheap classifier model and returns `RouterDecision` via structured output (ADR-0025):

```python
class RouterDecision(BaseModel):
    provider: Literal["openai", "anthropic", "google", "deepseek", "xai"]
    model: str
    temperature: float = 0.2
    reason: str  # audit-log-worthy explanation
    fallback: list[tuple[str, str]]  # ordered (provider, model) pairs
```

The classifier runs on a small model — `claude-haiku-4-5`, `gpt-5.6-luna`, or `gemini-3.5-flash-lite` — whose cost per call is budgeted to ≤5% of the average answer call. If the router classifier approaches the cost of the answer call, the economics collapse and we go back to static per-intent mapping.

### Decision matrix (initial)

| Intent | Primary | Fallback | Reason |
| --- | --- | --- | --- |
| `contraindications`, `session_prep` | `claude-opus-5` / `claude-sonnet-5` | `gpt-5.6-sol` | Safety-adjacent reasoning; Claude's extended thinking for required disclaimers |
| Tier-3 sport contraindications (combat / Olympic weightlifting / equestrian, ADR-0061) | `claude-opus-5` (+ DebateGraph per ADR-0054) | `gpt-5.6-sol` | Maximum safety budget; debate enrolment candidate |
| `service_info`, `recovery` (routine FAQ) | `deepseek-v4-flash` or `gemini-3.6-flash` | `gpt-5.6-luna` | Low stakes, price-sensitive |
| `pricing` | `gemini-3.5-flash-lite` | `gpt-5.6-luna` | Small deterministic lookups |
| Query with retrieved context >200k tokens | `claude-sonnet-5` (1M, flat pricing) | `deepseek-v4-pro` (1M, flat) | **Chosen for flat pricing across the window, not for width.** Every candidate now holds ~1M; three of them add a surcharge in exactly this range (Gemini Pro $4 / $18, Grok 4.3 $2.50 / $5.00, GPT-5.6 Sol $10 / $45 charged on the whole request above 272k). Claude and DeepSeek do not, which makes the cost of a long-context query predictable instead of step-shaped |
| Query with retrieved context >32k but ≤200k | `claude-sonnet-5` | `gemini-3.6-flash` | Solid synthesis, mid-context efficient |
| `off_topic`, `abuse` | — | — | Canned response, no LLM call |

The matrix lives in `ops/config/model_routing.yaml`, versioned in git. Changes go through a PR so the history is auditable.

### Fallback behaviour

Every outbound provider call is wrapped in a `pybreaker` circuit (ADR-0006). When the circuit for the primary provider opens, the router cascades to the next pair in the `RouterDecision.fallback` list. A full cascade exhaustion returns the canned "I don't have an answer for that right now" from the graph's fallback node — it never surfaces as a 502 to the user.

### Cost and usage tracking

A `CostTracker` LangChain callback handler receives token usage on every call and produces two outputs:

- **Prometheus metrics**: `llm_tokens_total{provider, model, kind=input|output|cached}`, `llm_cost_usd_total{provider, model}`, `llm_latency_seconds_bucket{provider, model}`.
- **Langfuse traces**: per-generation, with `RouterDecision.reason` attached as metadata.

Daily budget alerts fire at 80% and 100% of the configured monthly ceiling per provider.

### Interaction with prompt caching

The multi-provider layer is above ADR-0023 — each provider's cache behaviour is handled inside its `BaseChatModel` wrapper. Routing decisions do not undermine caching: the router produces a stable mapping intent → provider, so a given intent's cached prefix stays with the same provider across requests.

## Consequences

**Easier:**

- Right model for the right job, observable at the decision-log level.
- Cost control: a cheap intent does not pay for a premium model; a safety-sensitive intent does not ride on a cheap one.
- Provider outage degrades the specific intent class, not the whole service.
- Adding a sixth provider is a factory entry + a matrix row, not a refactor.

**Harder:**

- Five API keys to secure, rotate, and budget. Each provider's ToS and regional availability add operational complexity.
- The router itself adds 200–400 ms latency per request (classifier call). Mitigated by caching router decisions on the query-hash level for ~60 seconds.
- Integration tests either mock five providers (approximating reality) or call real endpoints with real keys (expensive, rate-limited). We default to mocks with a weekly real-API smoke in staging.
- The decision matrix is a living artefact. Drift between matrix and actual provider performance is inevitable; periodic calibration is a named operational task.

## Alternatives considered

### Single provider (OpenAI-only)

Simple. Wrong for a multi-intent system with safety-critical categories, and gives no hedge against a pricing change or a regional outage.

### OpenRouter or similar aggregator

Trades five API keys for one, at the cost of an additional middleman (latency, margin, an extra trust boundary). It also hands routing policy to that middleman — and routing here is safety-relevant, since intent class decides which provider and which model tier answers — while collapsing five independent failure domains into one: an aggregator outage takes down every provider at once. A commercial deployment could swap OpenRouter in behind the same `ChatModelFactory` interface without graph changes.

### User-facing provider toggle

"Let the client pick their model." Appropriate for a playground, not for a booking assistant whose safety posture depends on matching provider to intent. Rejected.

### Rule-based routing without a classifier model

A regex on the user query can classify 60–70% of intents cheaply. It fails exactly on the ambiguous cases that benefit most from correct routing — which is why the router is itself a model, even if a small one.
