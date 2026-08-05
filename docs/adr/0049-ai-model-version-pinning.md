# 0049. AI model version pinning

- **Status:** Proposed
- **Date:** 2026-04-22
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-22 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

LLM providers all ship two kinds of model identifiers:

- **Floating aliases** — `gpt-5`, `claude-opus-5`, `gemini-3.6-flash`. Point to whatever the provider has declared "current" for that family.
- **Pinned snapshots** — `gpt-5.6-sol-2026-07-09`, `claude-haiku-4-5-20251001`, `gemini-3.6-flash-001`. Immutable; the provider commits not to silently mutate behaviour behind them.

Anthropic's short model identifiers (`claude-opus-5`, `claude-sonnet-5`) are **aliases**, not snapshots, and the registry below records them as such where no dated snapshot has been published for that model yet. The exact snapshot string for any entry is read from the provider's model-list endpoint at pin time and never guessed — a snapshot ID that does not exist fails closed at the first API call, which is the correct failure, but it fails in production rather than in review.

Floating aliases are an operational trap. The provider rolls the alias over to a new snapshot on their schedule; a deploy you never made changes the behaviour of the model your service relies on. In a system with an eval gate, structured output contracts, and per-trace reproducibility (the posture established across [ADR-0025](0025-structured-output-default.md), [ADR-0028](0028-multi-agent-role-decomposition.md), [ADR-0040](0040-fine-tuning-strategy.md), [ADR-0048](0048-prompt-versioning-and-lifecycle.md)), floating aliases invalidate every one of those guarantees overnight.

[ADR-0024](0024-multi-provider-chat-model-router.md) established the router abstraction. It does not yet mandate pinning discipline. This ADR fills that gap and makes pinning a first-class part of the routing config.

## Decision

### Every model reference must be a pinned snapshot

Configuration (`ops/config/model_routing.yaml`, `sportlegion_ai/models.yaml`) lists only pinned snapshots. The registry as of **August 2026**:

```yaml
models:
  # Anthropic — top tier
  claude-opus-5:
    provider: anthropic
    snapshot: claude-opus-5
    alias: true          # no dated snapshot published; see the lint exemption below
    context_window: 1000000
    pricing:
      input_per_1m_usd: 5.00
      output_per_1m_usd: 25.00
      cache_read_per_1m_usd: 0.50
      cache_write_per_1m_usd: 6.25
    capabilities: [tool_calls, structured_output, vision, extended_thinking]
    deprecation_date: null

  # Anthropic — synthesis tier
  claude-sonnet-5:
    provider: anthropic
    snapshot: claude-sonnet-5
    alias: true          # no dated snapshot published; see the lint exemption below
    context_window: 1000000
    pricing:
      # Introductory rate through 2026-08-31; reverts to 3.00 / 15.00 after.
      input_per_1m_usd: 2.00
      output_per_1m_usd: 10.00
      cache_read_per_1m_usd: 0.20
      cache_write_per_1m_usd: 2.50
      price_change_date: 2026-08-31
    capabilities: [tool_calls, structured_output, vision]
    deprecation_date: null

  # Anthropic — cheap tier
  claude-haiku-4-5:
    provider: anthropic
    snapshot: claude-haiku-4-5-20251001
    context_window: 200000
    pricing:
      input_per_1m_usd: 1.00
      output_per_1m_usd: 5.00
      cache_read_per_1m_usd: 0.10
      cache_write_per_1m_usd: 1.25
    capabilities: [tool_calls, structured_output, vision]
    deprecation_date: null

  # OpenAI — frontier tier (GPT-5.6 family released 2026-07-09)
  gpt-5.6-sol:
    provider: openai
    snapshot: gpt-5.6-sol-2026-07-09
    context_window: 1050000
    max_output_tokens: 128000
    pricing:
      input_per_1m_usd: 5.00
      output_per_1m_usd: 30.00
      # Above 272k input the higher rate applies to the ENTIRE request, not
      # only to the tokens past the threshold. A 273k-token prompt costs
      # double a 271k one — the cost curve has a cliff, not a slope.
      input_above_272k_per_1m_usd: 10.00
      output_above_272k_per_1m_usd: 45.00
      cache_read_per_1m_usd: 0.50
      cache_read_above_272k_per_1m_usd: 1.00
      cache_write_above_272k_per_1m_usd: 12.50
    capabilities: [tool_calls, structured_output, vision, extended_thinking]
    deprecation_date: null

  # OpenAI — balanced production tier
  gpt-5.6-terra:
    provider: openai
    snapshot: gpt-5.6-terra-2026-07-09
    context_window: 1050000
    max_output_tokens: 128000
    pricing:
      input_per_1m_usd: 2.00
      output_per_1m_usd: 12.00
      cache_read_per_1m_usd: 0.20
    capabilities: [tool_calls, structured_output, vision]
    deprecation_date: null

  # OpenAI — volume tier
  gpt-5.6-luna:
    provider: openai
    snapshot: gpt-5.6-luna-2026-07-09
    context_window: 1050000
    max_output_tokens: 128000
    pricing:
      input_per_1m_usd: 0.20
      output_per_1m_usd: 1.20
      cache_read_per_1m_usd: 0.02
    capabilities: [tool_calls, structured_output]
    deprecation_date: null

  # Google — flagship
  gemini-3.1-pro:
    provider: google
    snapshot: gemini-3.1-pro-001
    context_window: 1000000
    pricing:
      input_per_1m_usd: 2.00       # under 200k context
      input_above_200k_per_1m_usd: 4.00
      output_per_1m_usd: 12.00
      output_above_200k_per_1m_usd: 18.00
    capabilities: [tool_calls, structured_output, vision, long_context]
    deprecation_date: null

  # Google — synthesis tier
  gemini-3.6-flash:
    provider: google
    snapshot: gemini-3.6-flash-001
    context_window: 1048576
    pricing:
      input_per_1m_usd: 1.50
      output_per_1m_usd: 7.50
    capabilities: [tool_calls, structured_output, vision]
    deprecation_date: null

  # Google — classifier tier
  gemini-3.5-flash-lite:
    provider: google
    snapshot: gemini-3.5-flash-lite-001
    context_window: 1048576
    pricing:
      input_per_1m_usd: 0.30
      output_per_1m_usd: 2.50
    capabilities: [structured_output]
    deprecation_date: null

  # DeepSeek — cache-hit input is two orders of magnitude below cache-miss
  deepseek-v4-pro:
    provider: deepseek
    snapshot: deepseek-v4-pro-20260424
    context_window: 1000000
    pricing:
      input_per_1m_usd: 0.435
      output_per_1m_usd: 0.87
      cache_read_per_1m_usd: 0.003625
    capabilities: [tool_calls, structured_output]
    deprecation_date: null

  deepseek-v4-flash:
    provider: deepseek
    snapshot: deepseek-v4-flash-20260424
    context_window: 1000000
    pricing:
      input_per_1m_usd: 0.14
      output_per_1m_usd: 0.28
      cache_read_per_1m_usd: 0.0028
    capabilities: [tool_calls, structured_output]
    deprecation_date: null

  # xAI — premium reasoning
  grok-4.5:
    provider: xai
    snapshot: grok-4.5-20260601
    context_window: 500000
    pricing:
      input_per_1m_usd: 2.00
      output_per_1m_usd: 6.00
    capabilities: [tool_calls, structured_output, vision]
    deprecation_date: null

  # xAI — general-purpose tier
  grok-4.3:
    provider: xai
    snapshot: grok-4.3-20260430
    context_window: 1000000
    pricing:
      input_per_1m_usd: 1.25
      output_per_1m_usd: 2.50
      input_above_200k_per_1m_usd: 2.50
      output_above_200k_per_1m_usd: 5.00
      cache_read_per_1m_usd: 0.20
      cache_read_above_200k_per_1m_usd: 0.40
    capabilities: [tool_calls, structured_output]
    deprecation_date: null
```

Keys on the left (`claude-haiku-4-5`, `gpt-5.6-terra`) are **our** stable identifiers used in code; `snapshot` is the provider-facing pinned ID actually sent in the API call. The separation means:

- Code never references provider snapshots directly.
- Upgrading a snapshot is a config change, not a code change.
- If a provider changes their snapshot naming convention, code is insulated.

### CI lint: no floating aliases anywhere

A repo-level CI check greps for patterns that indicate a floating alias slipped in:

- `gpt-5(?!\.\d)` — `gpt-5` not followed by a minor version (`gpt-5.6-sol`, `gpt-5.6`).
- `gpt-5\.\d(-\w+)?(?!-\d)` — `gpt-5.6-sol` etc. not followed by a date suffix.
- `claude-(opus|sonnet|haiku)-\d+(-\d+)?(?!-\d{8})` — Claude models without an `-YYYYMMDD` snapshot suffix.
- `claude-.*-latest` — explicit "latest" alias.
- `gemini-(\d|\d\.\d)-(pro|flash|flash-lite)(?!-\d{3})` — Gemini without `-NNN` snapshot suffix.
- `deepseek-v\d(-\w+)?(?!-\d{8})` — DeepSeek without date-suffix snapshot.
- `grok-\d(\.\d)?(-\w+)?(?!-\d{8})` — Grok without date-suffix snapshot.
- Any `snapshot:` value in YAML that does not end with `-\d{8}`, `-\d{3}`, or a recognised pinned-suffix pattern.

**One exemption, and it is data-driven rather than a hand-maintained allowlist.** Some providers publish a model without ever publishing a dated snapshot for it — Anthropic's `claude-opus-5` and `claude-sonnet-5` are the current case. The registry marks those entries `alias: true`, and the lint skips any identifier whose registry entry carries that flag. The exemption therefore lives in one place, is visible in the registry itself, and disappears automatically the day the provider publishes a dated snapshot and the flag is removed.

An `alias: true` entry is a **known, bounded loss of reproducibility**: the provider may roll the alias to new weights without notice, which is exactly what this ADR exists to prevent everywhere else. Two mitigations apply — the observability labels record the alias so a behavioural shift is at least correlatable with a date, and the eval suite runs on schedule rather than only on registry change, so a silent roll shows up as an eval delta rather than as a production surprise.

Lint failure blocks the PR. Overrides beyond the registry flag require an explicit waiver comment (`# lint: model-alias-ok — reason: dev-only fixture`).

### Model registry loaded at boot

`ChatModelFactory.get(logical_name)` resolves a logical name (`claude-haiku-4-5`) to the pinned snapshot via the registry. Assertions at boot:

- Every model referenced by `model_routing.yaml` (or any `RouterDecision` default) exists in the registry.
- Every `deprecation_date` in the past → refuse to boot.
- Every `deprecation_date` within 14 days → warn loudly, emit `ai_model_deprecation_imminent{model}` metric.
- Every `deprecation_date` within 60 days → CI warning (non-blocking), reminder to schedule the upgrade.

### Upgrade workflow

1. Provider announces new snapshot (e.g., `claude-haiku-4-5-20260501`).
2. Add the new entry to `models.yaml` alongside the existing one (`claude-haiku-4-5-next` or versioned key).
3. Run the eval harness against the new snapshot for every prompt that routes to the `claude-haiku-4-5` logical name ([ADR-0048](0048-prompt-versioning-and-lifecycle.md) and [ADR-0040](0040-fine-tuning-strategy.md) eval machinery).
4. If eval passes: flip the logical-name → snapshot mapping behind a feature flag ([ADR-0034](0034-feature-flags-progressive-delivery.md)). Progressive rollout 10% → 50% → 100% over 48h with dashboards monitored.
5. Keep old snapshot entry for 30 days as rollback. Then delete.
6. If eval regresses: open an issue, stay on the old snapshot, retry next provider release.

### Renovate-style automation

A scheduled job (weekly) polls provider changelogs for new snapshots of models we list. If found, it opens a draft PR:

- Adds the new snapshot to `models.yaml`.
- Runs eval in CI against all relevant prompt + skill eval sets.
- Posts the delta vs current snapshot in the PR body.

Human reviews and merges. No auto-merge — upgrades are a human decision based on eval results.

### Traceability

Every LLM call records the pinned snapshot in three places:

- Langfuse generation: `model` field = pinned snapshot string (not logical name).
- Prometheus: `ai_llm_call_total{provider, model_snapshot, logical_name, outcome}`.
- Cost tracker ([ADR-0033](0033-cost-model-methodology.md)): `llm_cost_usd_total{provider, model_snapshot}` so cost-per-snapshot is visible; an expensive rollout shows up on the dashboard.

Replaying a trace against the exact snapshot is possible as long as the provider still serves that snapshot. When a provider deprecates a snapshot, replay becomes best-effort; traces older than the deprecation warning are flagged in Langfuse.

### Embeddings model: same discipline

Embedding models are historically less aggressive with snapshot naming (OpenAI's `text-embedding-3-large` has no date suffix). Where the provider offers snapshots, pin them. Where they don't, document the un-pinnability in the registry (`snapshot: null, reason: provider does not publish snapshots`) and add an explicit banner in ops runbooks that this model is *not* reproducible across re-embeddings. [ADR-0051](0051-qdrant-usage-patterns.md) covers the re-embedding strategy when the underlying model shifts.

### Fine-tuned models

A fine-tuned model is its own pinned snapshot (e.g., `ft:gpt-5.6-luna-2026-07-09:sportlegion:retrieval-v3`). Registry entry mirrors a standard snapshot entry, with `base_snapshot` added. Fine-tune governance is in [ADR-0040](0040-fine-tuning-strategy.md); this ADR just ensures they live in the same registry and get the same observability labels.

### Router output is a snapshot

[ADR-0024](0024-multi-provider-chat-model-router.md) `RouterDecision` emits logical names. The factory resolves to the snapshot at call time. Structured outputs from the router that include `model` refer to logical names; internal resolution is the factory's job.

## Consequences

**Easier:**
- Behaviour reproducibility: a trace from three months ago can be replayed against the exact snapshot (until provider deprecation).
- Regression correlation: "behaviour changed on 2026-05-12" — check which snapshot flipped on that date.
- Cost accounting per snapshot — visible when a provider silently changes pricing on a new snapshot.

**Harder:**
- Registry maintenance — every model ever used is tracked.
- Snapshot proliferation — providers ship new snapshots every few months; stale entries must be pruned on the 30-day cadence.
- Initial setup of the eval harness for each routed model — one-time cost per logical name.

## Alternatives considered

### Use floating aliases, trust the provider

Zero setup. Every behavioural regression becomes "was this us or them?" with no audit trail. **Rejected.**

### Pin at call site in Python

`client.messages.create(model="claude-haiku-4-5-20251001", ...)`. Works but scatters the pinning across the codebase; upgrading one snapshot means finding every call site. **Rejected in favour of centralised registry.**

### Pin only in the router config, leave call sites untouched

Similar failure mode to above — direct LangChain `ChatAnthropic(model_name=...)` invocations outside the router would drift. The CI lint check is what makes the registry the single point of truth. **Mitigated by the lint rule rather than accepted as an alternative.**

### Auto-upgrade on eval pass

Tempting. But snapshot rollouts can have failure modes invisible to a static eval set (latency regressions, new guardrails that refuse requests we care about, subtle tone shifts). Human-in-the-loop on the upgrade decision is cheap insurance. **Rejected.**
