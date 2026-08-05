# 0025. Structured outputs as the default for all non-user-facing LLM calls

- **Status:** Proposed
- **Date:** 2026-04-14
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-14 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The RAG pipeline (ADR-0016) contains multiple decision nodes whose output is consumed by subsequent nodes, not rendered to the user. Every one of them must return a value the rest of the graph can act on — a classification, a boolean, a list of tags, a structured routing decision. The historic approach is to parse a model's free-form text output with a regex; the failure mode is well-known and routinely breaks in production the first time the model emits "I'm happy to help! The category is: service_info" instead of `service_info`.

Every major provider supports provider-enforced structured output as of 2026, with different surface APIs:

- **OpenAI / DeepSeek / xAI** — `response_format={"type": "json_schema", "json_schema": {..., "strict": true}}`. When `strict: true`, the model cannot produce output that violates the schema — validation is on the provider side, not ours.
- **Anthropic** — forced tool calling: `tools=[{"name": "emit_X", "input_schema": {...}}]` with `tool_choice={"type": "tool", "name": "emit_X"}`.
- **Google Gemini** — `response_mime_type="application/json"` with `response_schema=<PydanticModel>`.

LangChain abstracts all three through `model.with_structured_output(PydanticModel)`, compiling to the correct provider-specific surface. Using the abstraction keeps application code identical across providers selected by ADR-0024.

## Decision

### Non-user-facing LLM calls use structured output

Every LLM call whose result is consumed by the next node declares a Pydantic schema and invokes `.with_structured_output(Schema)`. The binding is the default, not a special case.

Nodes that mandate structured output:

| Node | Schema | Role |
| --- | --- | --- |
| `model_router` (ADR-0024) | `RouterDecision` | Which provider/model to use |
| `intent_router` (ADR-0016) | `IntentClassification` | Which intent the query belongs to |
| `grounding_check` (ADR-0016) | `GroundingVerdict(grounded: bool, confidence: float, missing: list[str])` | Whether retrieved context supports an answer |
| `safety_filter` (ADR-0016) | `SafetyReview(disclaimers: list[DisclaimerCategory], blocked: bool)` | Which disclaimers to append, hard-block if needed |
| Future `tool_call_planner` | `ToolCallPlan` | Which tools to call and with what arguments |

### User-facing generation is also enveloped

The final `generator` node produces a free-form answer string, but that string does not leave the graph bare. The `respond` node wraps it in an `AnswerEnvelope`:

```python
class SourceRef(BaseModel):
    doc_slug: str
    version: int
    chunk_index: int

class AnswerEnvelope(BaseModel):
    answer: str                             # model-generated prose
    sources: list[SourceRef]                # from retriever, not model
    disclaimers: list[DisclaimerCategory]   # from safety_filter
    locale: str
```

The `answer` field is the only free-form part. Everything else is typed and validated. This matters for the API contract (ADR-0002 service boundaries) and for insecure-output handling (ADR-0016): a malformed model response cannot produce a malformed API response.

### `strict: true` is non-negotiable where supported

OpenAI, DeepSeek, and xAI's `strict: true` flag is always on. LangChain's `.with_structured_output(Schema)` sets it automatically; code review rejects any call that disables it. Anthropic's equivalent (forced tool choice) is equally non-negotiable. Gemini's `response_schema` is validated provider-side and treated the same way.

### Schema constraints imposed by `strict`

Provider-side validation imposes real constraints on schema shape, which LangChain surfaces as exceptions at bind time rather than at call time if a schema is incompatible:

- No discriminated unions at the top level on OpenAI strict mode — use a flat schema with a discriminator field.
- Deep nesting (>5 levels) is rejected by some provider validators — we keep schemas flat.
- Every field is either required or explicitly `Optional` — ambiguity is not allowed.

These are enforced at schema-definition time via a `validate_strict_compat(Schema)` helper run in unit tests, so a developer adding an incompatible schema learns about it in CI, not from a production 500.

### Token cost

Sending a schema with every request adds a few hundred tokens. Offset by prompt caching (ADR-0023) — the schema is part of the static prefix and cached together with system prompt and tools.

## Consequences

**Easier:**

- No regex parsing of model output anywhere in the codebase. A schema mismatch is a typed error with a clear message, not a silent drift.
- Refactoring (rename a field, add a new variant) is compile-time safe — `mypy` catches callers that have not been updated.
- Logs and traces carry strongly-typed LLM output, which makes post-hoc analysis straightforward.
- Cross-provider behaviour is consistent; a node's interface does not change when the router sends it to a different provider.

**Harder:**

- Schemas are a real artefact to design. An oversized schema sent on every request is dead weight in the token budget; an undersized schema that needs a follow-up call costs latency.
- OpenAI `strict: true` support lags on newly released models by days to weeks; integration tests pin model versions that have strict support.
- Schema evolution requires care — adding a new required field to a `RouterDecision` breaks older code paths. We use new optional fields plus an explicit migration plan.

## Alternatives considered

### JSON mode (legacy `response_format: {"type": "json_object"}`)

Guarantees valid JSON syntax; does not guarantee schema adherence. Considered legacy by OpenAI themselves as of 2026. Rejected.

### Free-form text + server-side parsing

The default for most codebases; reliably breaks under unexpected model chattiness. The concrete failure (a production bug where the model returned "Absolutely! category: service_info" and the regex missed it) is the exact reason structured output exists as a provider feature.

### Instructor library (pure Python layer on top of raw SDKs)

Good tool, duplicates the abstraction LangChain already provides. For a codebase already committed to LangChain primitives (ADR-0022), adding Instructor would be parallel infrastructure.

### Custom Pydantic validator over raw strings

A half-measure — validates format but cannot make the model produce correct format in the first place. The provider-side validation is the distinguishing feature of structured output; validating after the fact misses the point.
