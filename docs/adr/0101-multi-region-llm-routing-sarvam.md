# 0101. Multi-region LLM routing — Sarvam AI for India, language-aware auto-route

- **Status:** Proposed
- **Date:** 2026-05-09
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-09 — Proposed (design pass for India region; concretises the LLM-router strategy from [ADR-0024](0024-multi-provider-chat-model-router.md) with India-specific provider — Sarvam AI — and language-aware auto-routing logic).

## Context

The platform's AI assistant ([ADR-0016](0016-rag-as-langgraph-stategraph.md)) uses a multi-provider LLM router ([ADR-0024](0024-multi-provider-chat-model-router.md)) — Anthropic Claude as primary for reasoning-heavy tasks, OpenAI as secondary, both routed by capability/latency/cost/policy. This was designed pre-India and assumed only Western LLM providers.

India presents two distinct opportunities and one constraint:

1. **Sarvam AI** — Indian LLM provider, open-sourced **Sarvam-30B** and **Sarvam-105B** in February 2026. Sarvam's product line splits by modality, and the split matters for this ADR: **Sarvam-105B is the chat / instruction-following LLM**; **Saaras is a speech model** (speech-to-text and speech-to-text-translation), **not** a chat endpoint; **Bulbul** is the text-to-speech model. Coverage differs per modality too — **23 languages for STT and translation (22 scheduled Indian languages plus English)**, **11 languages for TTS via Bulbul**. Pricing in INR, ~20-30% cheaper than OpenAI for Indic-language tasks. API stable; production-ready.

2. **Indic-language conversation quality**: For Hindi/Indic conversations, Western LLMs (Claude, GPT) handle the language but have weaker grasp of cultural context, code-mixing (Hinglish), regional idioms, transliteration variants. Sarvam, trained primarily on Indic corpora, performs measurably better on these.

3. **DPDP / data residency awareness**: Per [ADR-0098](0098-dpdp-act-compliance-posture.md), the platform's posture under DPDP is SDF-ready. While DPDP's negative-list cross-border model permits transfers to US (today), an India-resident inference path strengthens the privacy posture and reduces breach blast-radius.

Sarvam's positioning fits naturally as an additional provider in the existing router. The question is *how* to route — manual config per tenant, or automatic detection by language?

## Decision

**Sarvam AI is added as a fourth provider in the LLM router (alongside Anthropic, OpenAI, and the optional secondary providers). Routing follows two layers:**

1. **Tenant-configurable provider preference** — tenant can select its preferred provider roster in admin settings (e.g. "prefer Sarvam for Indic, Anthropic for everything else").
2. **Language-aware auto-routing as default fallback** — when no explicit tenant preference is set, the router auto-detects conversation language and routes Hindi/Indic-detected calls to Sarvam, English/non-Indic to Anthropic/OpenAI.

Combined: explicit tenant config wins where set; auto-routing fills the gap.

### Provider roster

| Provider | Strength | Endpoint Region | Cost (relative) |
|---|---|---|---|
| **Anthropic Claude** | Reasoning, long-context, tool use | US (no IN region; Bedrock cross-region from ap-south-1 available) | Baseline (1.0×) |
| **OpenAI GPT-5.6** | Reasoning, multilingual baseline | US (data residency at-rest in IN confirmed for Enterprise; inference still US) | Baseline (~1.0×) |
| **Sarvam-105B** | Indic languages, India-specific cultural context, Hinglish | IN (native) | ~0.7-0.8× for Indic; ~1.2× for English (English not their strength) |
| **OpenAI Batch API** | Async / large-batch / cost-sensitive | US | ~0.5× of standard OpenAI |

### Routing decision tree

```
On AI request:
  1. Tenant preference set? Use it (with fallback chain)
  2. Else: detect conversation language
       - Indic detected (Hindi / Bengali / Tamil / Telugu / Marathi / etc.):
           → Primary: Sarvam-105B
           → Fallback: Anthropic Claude (handles Indic adequately)
       - English / mixed / unknown:
           → Primary: Anthropic Claude
           → Fallback: OpenAI GPT-5.6
  3. Apply per-call constraints (cost cap, latency SLA, capability requirements)
  4. Apply Presidio redaction at egress per ADR-0100
  5. Execute call, retry on transient failure with circuit breaker per ADR-0008
```

### Language detection

Lightweight language classifier runs on the conversation history (not a per-token classifier — the language is generally stable within a conversation):

- **Library**: `lingua-language-detector` (Python, fast, accurate, 75+ languages). Its Indic coverage is **partial** — Bengali, Gujarati, Hindi, Marathi, Punjabi, Tamil and Telugu are supported; **Kannada, Malayalam and Odia are not**, and all three are languages this ADR routes to Sarvam. Those three are identified by a Unicode script-range pre-check before lingua runs, since each has an unambiguous block of its own
- **Confidence threshold**: ≥0.8 for routing decision; below threshold, route to Anthropic (safe default)
- **Caching**: per-conversation language is cached in Redis with conversation TTL; not re-detected on every turn
- **Mixed-language**: code-mixed Hinglish is the trickiest; lingua handles via dominant-language detection. Edge cases route to Sarvam (handles Hinglish best).

### Tenant configuration

In admin panel, tenant can set:

```yaml
llm_provider_preferences:
  primary: anthropic        # claude | openai | sarvam
  fallback: openai          # claude | openai | sarvam
  indic_route_override:     # if set, overrides auto-routing for Indic
    primary: sarvam
    fallback: anthropic
  cost_cap_per_request_inr: 5.0   # circuit-breaker on cost
  latency_p95_target_ms: 2500     # router selects provider with best fit
```

Defaults are sensible for Indian tenants (Sarvam-favouring) and Western tenants (Anthropic-favouring).

### Sarvam integration

In `sportlegion_ai`:

```
sportlegion_ai/
├── providers/
│   ├── anthropic_provider.py
│   ├── openai_provider.py
│   ├── sarvam_provider.py        # NEW
│   └── router.py                  # multi-provider routing logic
```

Sarvam SDK: REST API, OpenAI-compatible chat-completions interface (per Sarvam's published API spec), simplifies the integration — no new SDK paradigm to learn.

### Embeddings

Sarvam offers Indic embedding models. Decision: keep **OpenAI text-embedding-3-large** as primary embedding model for now (best general-purpose performance, English-strong); evaluate Sarvam embeddings for Indic-only tenants in future ADR.

Vector store remains Qdrant per [ADR-0051](0051-qdrant-usage-patterns.md); embedding choice is independent of vector store.

### STT / TTS for voice (where applicable)

This is where **Saaras** belongs — it is a speech model, not the chat model. Sarvam's speech stack has the widest Indic coverage of any provider for Indic, with asymmetric language coverage that has to be planned around:

- **STT and speech translation (Saaras)** — **23 languages**: the 22 scheduled Indian languages plus English
- **TTS (Bulbul)** — **11 languages**, a strict subset of the above

The gap is operationally real: a language can be *understood* by the platform but have no synthesised voice, so any voice flow must check TTS coverage separately from STT coverage and fall back to text (or English audio) where Bulbul has no voice. For voice features (currently scoped to OTP IVR per [ADR-0105](0105-voice-ivr-exotel-fallback.md)), Saaras/Bulbul are preferred for IN; OpenAI Whisper (or Anthropic when available) for non-IN.

### Reranking

Cohere Rerank remains primary per [ADR-0043](0043-reranker-cohere-with-bge-fallback.md). Sarvam doesn't offer a reranker product currently. BGE remains self-hosted fallback.

### Cost-aware routing

Per-tenant cost cap drives some routing decisions:

- For high-volume Indian tenants, Sarvam's 20-30% lower per-call cost on Indic dominates the savings argument
- Cost-cap circuit breaker: if per-tenant LLM spend in current period crosses threshold, router downgrades to cheaper providers; user-facing experience unchanged but model capability slightly reduced

### Failure handling

If Sarvam is unavailable:

- Retry once with exponential backoff
- Fall back to Anthropic Claude (Sarvam → Claude is the default fallback chain)
- Persistent Sarvam failure: monitoring alert; circuit breaker opens; routing skips Sarvam for cooldown period

If Anthropic and OpenAI are both down (very rare combination), Sarvam serves as third-source for English content as well — quality drop accepted in degraded mode.

### Observability

Per-provider metrics:

- `llm_request_count_total{provider,language,tenant}`
- `llm_request_latency_seconds{provider,language,tenant}`
- `llm_request_cost_inr_total{provider,tenant}`
- `llm_provider_failure_total{provider,error_class}`

Cost dashboards split by provider + tenant; helps validate that auto-routing actually does shift Indic traffic to cheaper Sarvam path.

### What's *not* in this ADR

- Self-hosted Sarvam (deferred — Sarvam's open-sourced models could be self-hosted, but operational cost not justified at current scale; future ADR amendment if conditions change)
- Indic-tuned reranker (Sarvam doesn't ship one; deferred)
- Krutrim AI evaluation (declined for now — weaker benchmarks; can be revisited)

## Consequences

**Easier:**

- **Better Indic conversation quality** — Hindi/Indic users get materially better assistant interactions on average compared to Anthropic/GPT-only.
- **DPDP posture strengthened** — Sarvam's IN-region inference reduces cross-border data flow for Indic-routed traffic.
- **Cost savings on high-volume Indic traffic** — 20-30% lower per-call cost adds up at scale.
- **Provider concentration reduced** — three real providers in the roster reduces single-vendor risk.
- **Sarvam's STT/TTS** unlocks voice features for Indic users without quality compromise.

**Harder:**

- **Three providers to maintain** — SDK upgrades, API deprecations, prompt-format differences require ongoing attention.
- **Language detection adds latency** — small (~5-10ms) but real; cached per-conversation to amortise.
- **Edge cases in mixed-language conversations** — Hinglish detection sometimes misroutes; mitigation by routing-to-Sarvam-by-default for Indian-region tenants.
- **Quality calibration ongoing** — Sarvam's outputs need eval pipelines comparable to Anthropic/OpenAI; per [ADR-0049](0049-ai-model-version-pinning.md), version pinning + eval rotation extended to cover Sarvam.

## Alternatives considered

### Anthropic + OpenAI only (status quo)

Decision rejected — leaves significant quality and cost benefit on the table for the IN market; weakens DPDP posture relative to having an IN-resident inference path.

### Sarvam only for IN tenants (no English-language path on Sarvam)

Decision rejected — language-aware auto-routing handles the same problem more cleanly; tenants don't need to know the English/Indic split.

### Krutrim AI as Indic provider (instead of Sarvam)

Decision rejected — Krutrim's benchmarks and API stability are weaker than Sarvam's as of Q2 2026. Sarvam's Feb 2026 open-sourcing of 30B/105B is a strong signal of maturity.

### Bhashini (government-run NLP) as Indic provider

Decision rejected — Bhashini is translation/STT-focused, not a general LLM. Useful as STT/TTS supplement; not as conversational LLM.

### Self-hosted open-source Sarvam-30B on platform infrastructure

Decision deferred — operational cost (GPU hosting, model serving infrastructure, ongoing eval) significant; current managed-API path satisfies need; future ADR if conditions warrant.

## See also

- [ADR-0008](0008-timing-and-ttl-constants.md) — circuit breaker thresholds for provider failover
- [ADR-0016](0016-rag-as-langgraph-stategraph.md) — AI pipeline using router
- [ADR-0024](0024-multi-provider-chat-model-router.md) — multi-provider router (this ADR is a concretion)
- [ADR-0033](0033-cost-model-methodology.md) — cost model now includes Sarvam line
- [ADR-0040](0040-fine-tuning-strategy.md) — fine-tuning strategy (Sarvam open-source enables future fine-tuning)
- [ADR-0041](0041-openai-batch-api-for-offline-workflows.md) — batch processing complementary to real-time
- [ADR-0043](0043-reranker-cohere-with-bge-fallback.md) — reranker (unchanged)
- [ADR-0049](0049-ai-model-version-pinning.md) — version pinning extended to Sarvam
- [ADR-0051](0051-qdrant-usage-patterns.md) — vector store unchanged
- [ADR-0098](0098-dpdp-act-compliance-posture.md) — DPDP posture this strengthens
- [ADR-0100](0100-pii-redaction-presidio.md) — Presidio redaction applies to all providers including Sarvam
- [ADR-0105](0105-voice-ivr-exotel-fallback.md) — Sarvam STT/TTS for voice
