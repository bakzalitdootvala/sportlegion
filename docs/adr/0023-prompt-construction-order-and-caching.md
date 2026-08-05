# 0023. Prompt construction order and caching strategy

- **Status:** Proposed
- **Date:** 2026-04-13
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-13 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Every major LLM provider — OpenAI, Anthropic, Google Gemini, DeepSeek, xAI — supports prompt caching in some form as of 2026. The concrete mechanics differ (automatic prefix matching, explicit `cache_control` breakpoints, named `CachedContent` resources), but the contract they share is identical: **cache hits require a stable prefix**. Any byte that changes early in the prompt invalidates everything after it.

Discount rates range from 50% (OpenAI cached input) to 90% (Anthropic cache read, DeepSeek cache hit, Gemini 2.5+ explicit cache). For a system that makes N LLM calls per minute with a 2–4 KB system prompt, the difference between "cached" and "not cached" is roughly one order of magnitude of monthly spend.

The concrete failure mode is well-documented: a developer building a prompt inline with `f"{system}\n{user_query}\n{retrieved_context}"` in a node function. The order works logically but defeats caching entirely — the dynamic `user_query` lands inside the prefix, the retrieved context varies per query, and the cache hit rate sits near zero.

A secondary concern: Anthropic's default `cache_control` TTL is **5 minutes**, short enough that a prefix can expire between turns of a single conversation, and the provider has changed this default before without ceremony. Our code must be explicit about TTL, not assume the provider default.

## Decision

### Canonical block order

Every LLM call assembles its prompt in this fixed order:

```
1. System prompt              │ static, hash-stable across all requests of a role
2. Tool definitions           │ static, changes only on deploy
3. Few-shot examples          │ loaded from versioned files at boot (ADR-0027) —
                              │ byte-identical across every request of a deploy
─── cache boundary ───────────┤  cache_control on this cut for Anthropic
4. Retrieved RAG context      │ per-query — not cached
5. Conversation history       │ accumulating — rolled up periodically (see below)
6. User query                 │ dynamic — never cached
```

**Note on the cache boundary placement.** The Anthropic `cache_control` marker sits at the end of block 3, so the few-shot pack is inside the cached prefix rather than outside it. That is possible because [ADR-0027](0027-few-shot-examples-as-versioned-files.md) keeps the pack in versioned files loaded once at boot: the bytes cannot change while the process runs, which is exactly the stability a cached prefix requires. The boundary falls after block 3 and before block 4 because block 4 is the first genuinely per-query content.

No node builds its prompt by string concatenation. All prompt assembly goes through `PromptBuilder` (module `sportlegion_ai.prompt.builder`) which enforces this order. A node that needs to emit an LLM call calls `builder.build(intent, retrieved, history, query)` and receives a ready `ChatPromptTemplate` or message list.

### Per-provider specifics

- **OpenAI, DeepSeek, xAI** — automatic prefix matching. No cache markers in code; stable prefix order is sufficient. OpenAI engages caching at ≥1024 tokens of prefix.
- **Anthropic** — explicit `cache_control` placed at the end of block 3, with `ttl: "1h"` unless the call profile is already sub-5-minute (in which case the 5-minute default is fine and the 2× write multiplier of the 1-hour tier is avoided). The marker applies to the whole prefix up to that point.
- **Gemini 2.5+** — implicit caching by default (no storage cost, no configuration). Explicit `CachedContent` via the API is reserved for very large static contexts (>128k tokens) where the storage fee ($4.50/M tokens/hour Pro, $1.00 Flash) still undercuts the per-request savings.

### Observability

Every LLM call emits structured log fields and Prometheus metrics:

- `llm_cache_hit_ratio{provider, model, intent}` — histogram, updated from the `usage` object returned by the provider.
- `llm_cached_tokens_total{provider, model}` — counter.
- `llm_uncached_tokens_total{provider, model}` — counter.

These feed a Grafana panel. A sustained drop in cache hit ratio on a specific intent is a leading indicator that the prompt assembly got reordered somewhere — treated as a warning-level alert, not a critical one (the system works, it just costs more).

### Conversation history and cache decay

A growing conversation history breaks Anthropic caching on each turn: every new message invalidates the cache beyond itself. Two compensations:

1. **Periodic rollup.** After N turns, summarise the older history into a compact canonical form and reset the cache boundary. The summary is stable; the tail grows until the next rollup.
2. **Accept the decay.** For the RAG assistant the conversation is short (usually one or two turns). For a future multi-turn agent we revisit this.

## Consequences

**Easier:**

- Cache hit ratio becomes an observable signal, not a hope.
- New nodes wire through `PromptBuilder`, which makes cache-friendly ordering the default rather than a discipline.
- Provider-specific quirks (Anthropic TTL, Gemini explicit vs implicit) live in one place; application code does not branch on provider.

**Harder:**

- Anthropic `cache_control` is stateful and requires explicit handling; forgetting `ttl: "1h"` where the usage profile warrants it costs real money at scale.
- Gemini explicit caching has a storage-cost crossover point that must be computed per use case; the builder does not apply it universally.
- Testing cache behaviour requires integration against real provider APIs. Local unit tests can verify prefix stability but not cache engagement.

## Alternatives considered

### Let each node compose its own prompt

The path of least resistance, and the one that guarantees ~0% cache hit ratio. Rejected on cost grounds alone.

### One cached system prompt per provider, no few-shot packs

Stable and cheap, but sacrifices the intent-conditioned few-shot quality. We cache the full static prefix (system + tools + few-shot) and take the hit-ratio benefit across intent classes.

### Provider-agnostic cache marker abstraction

A unified `@cacheable` decorator on prompt blocks that compiles to `cache_control` on Anthropic and a comment on OpenAI. Attractive but leaky — Gemini's `CachedContent` API is a separate resource lifecycle, not a per-request annotation. The honest shape is per-provider handling encapsulated in `PromptBuilder`, not a fake uniform abstraction.

### Only cache on expensive providers

"Ignore OpenAI caching, focus on Claude and Gemini." Works until OpenAI cost dominates — and the ordering discipline that produces Claude cache hits produces OpenAI cache hits for free. No reason to leave the OpenAI savings on the floor.
