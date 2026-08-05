# 0040. Fine-tuning strategy: opt-in per use case, mandatory eval gate, PII protection

- **Status:** Proposed
- **Date:** 2026-04-20
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-20 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

OpenAI's fine-tuning API supports supervised learning on `gpt-5.6-luna` and `gpt-5.6-terra` (JSONL with chat-format messages), Direct Preference Optimisation (DPO) on preference pairs, and Reinforcement Fine-Tuning (RFT) on the o-series reasoning models. Training costs a one-time fee proportional to the dataset size (roughly $10–50 per epoch on ~1k examples); inference on the fine-tuned model runs at approximately 4× the base model's input/output rate.

SportLegion already has several tools covering adjacent territory:

- **Few-shot examples from PostgreSQL** ([ADR-0027](0027-few-shot-examples-as-versioned-files.md)) — steers behaviour per-intent without model weight changes.
- **Structured output with `strict: true`** ([ADR-0025](0025-structured-output-default.md)) — enforces schema adherence.
- **Multi-provider routing** ([ADR-0024](0024-multi-provider-chat-model-router.md)) — picks the right model per intent.

Fine-tuning is an **additional** tool, not a replacement for any of these. The question is where it earns its cost (training effort + inference premium + OpenAI lock-in for the affected intent) and what gates prevent regression. Without those gates, a fine-tuned model is easier to ship *worse* than better: subtle over-fitting, stylistic drift, or PII leakage into weights that is then impossible to extract.

## Decision

### Fine-tuning is opt-in per use case

FT is never an architectural default. Each candidate use case goes through this ADR's gates before training even starts. The default answer is "no FT".

### Use cases where FT is appropriate

- **Tone-of-voice consistency.** When few-shot examples via [ADR-0027](0027-few-shot-examples-as-versioned-files.md) don't reliably produce the brand voice — especially on longer outputs where few-shot influence fades — a supervised fine-tune on ~1k curated examples from the gold-standard subset of `few_shot_examples` can bake the voice into the model. Primary candidate: `recovery` and `service_info` intents, where voice matters and the content is stable.
- **Cost-reduction via model substitution.** [ADR-0028](0028-multi-agent-role-decomposition.md) pins the Safety Reviewer Agent to Claude Sonnet 5 for consistency. A fine-tuned `gpt-5.6-luna` validated against the safety reviewer's historical verdicts on ~1k cases may replace Claude for the reviewer role at substantially lower cost — but only after the evaluation gate below clears.
- **Domain vocabulary.** Sport-industry-specific terms, contraindication language, and recovery terminology that base models handle imprecisely. Fine-tuning teaches the vocabulary once rather than repeatedly spending prompt-tokens defining it.

### Use cases where FT is explicitly NOT appropriate

- **Safety-critical behaviour without sufficient validation data.** Contraindication advice, medical-adjacent disclaimers. The risk of silent regression (FT model drops a required disclaimer in 2% of outputs) is not acceptable without ≥ 500 gold-standard adversarial cases per intent.
- **Multi-locale without enough examples per locale.** ~500 examples per locale is the minimum for useful FT; shipping with thin coverage on `hi-IN` while rich coverage on `en-US` produces a model that reinforces the English habits on Indian input.
- **Structured output enforcement.** Already handled by `strict: true` ([ADR-0025](0025-structured-output-default.md)). A fine-tuned model that "almost always" produces valid JSON is worse than `strict: true`, which produces it always.
- **Factual knowledge that belongs in retrieval.** Memorising catalogue descriptions into weights is the wrong axis. Put it in RAG; retrieval is updatable, weights are not.

### Training data preparation

- **Source**: the `is_gold_standard = true` subset of `few_shot_examples` ([ADR-0027](0027-few-shot-examples-as-versioned-files.md)), plus optionally hand-curated supplementary cases stored in `sportlegion_ai/training/supplements/{intent}/`.
- **Format**: OpenAI chat-messages JSONL: `{"messages": [{"role": "system", ...}, {"role": "user", ...}, {"role": "assistant", ...}]}`.
- **Minimum size**: 1 000 examples per intent for supervised FT, 500 preference pairs for DPO.

### PII scrubbing (mandatory, pre-upload)

Training data leaves our infrastructure and enters OpenAI's. Once weights are trained, any PII present in the training set is effectively baked into the model. Defences are stacked:

1. **NER pass.** `presidio-analyzer` (or equivalent) runs over every training example, flagging person names, phone numbers, email addresses, postal addresses, document numbers, medical record numbers, government IDs. Flagged spans are replaced with typed placeholders (`[PERSON]`, `[PHONE]`, etc.).
2. **Regex backstop.** Patterns for email, phone (multiple locales), credit-card-shape, JWT-shape, Stripe-key-shape, Telegram bot token shape — reuse the catalogue from [ADR-0012](0012-log-payload-sanitisation.md) log sanitiser.
3. **Human spot-check.** A random 10% of the scrubbed dataset is reviewed by a human before upload. A dataset with *any* surviving PII in the spot-check is rejected; the scrubber is fixed and the full set re-run.
4. **Automated audit.** The diff between raw and scrubbed datasets is stored age-encrypted in `sportlegion_ai/training/datasets/{intent}/{version}/` alongside the scrubbed JSONL. Diff is inspectable retroactively.
5. **Tenant isolation.** Training data for a use case is never mixed across intents, locales, or user cohorts without explicit documentation.

The PII-scrubbing pipeline is codified in `sportlegion_ai/training/sanitiser.py` with comprehensive unit tests; a change to the sanitiser that causes a regression on the test battery blocks merge.

### Evaluation gate (mandatory, pre-production)

A fine-tuned model does not reach production without passing an **A/B test on a regression set**:

- **Regression set size**: **≥ 100 test cases** per intent (500+ for safety-critical candidates, per the non-appropriate-uses list above). Cases live in `sportlegion_ai/tests/eval/{intent}/` as versioned git artefacts.
- **Composition**: golden happy-path cases (40%), edge-cases (30%), adversarial / red-team prompts (30%).
- **Scoring**: automated metrics per intent (answer grounding via source-citation check, tone adherence via embedding similarity to golden references, safety-verdict agreement with Claude for the safety-reviewer use case, structured-output validity). Plus manual spot-check on a 20% sample by a human who did not prepare the dataset.
- **Pass thresholds**:
  - FT model score ≥ base model score on the target metric.
  - FT model score within 5% of base on every *other* metric (no silent regressions).
  - No safety metric regressions at all (even 1% is a block).
  - No PII leakage in 100% of adversarial prompts that try to elicit it.
- A failed gate produces a dataset or training-config change, not a waiver. "We'll ship and fix it" is rejected.

### Progressive rollout

Even after passing the gate, an FT model ships behind a feature flag ([ADR-0034](0034-feature-flags-progressive-delivery.md)) with percentage rollout. SLO burn-rate ([ADR-0032](0032-slo-and-error-budget-policy.md)) per-flag-variant is watched; a regression during rollout flips the flag off and opens a post-mortem ([incident-response.md](../incident-response.md)).

### Lock-in acknowledgement

A fine-tuned OpenAI model has no equivalent on Anthropic, Gemini, DeepSeek, or xAI — those providers' fine-tuning ecosystems are incompatible with each other, and cross-training is not a supported flow. Consequences:

- Router decision matrix ([ADR-0024](0024-multi-provider-chat-model-router.md)) marks the affected intent as **OpenAI-locked-for-FT-variant**. The fallback chain, when it activates, selects a different *base* model at a different provider with *different behaviour*. This is accepted, documented, and alerted: `ai_ft_fallback_used_total{intent}` is a warning-level Prometheus alert, because the degradation is behavioural even when the service technically works.
- **Retraining cadence**: quarterly by default, or on the OpenAI base-model version deprecation notice. An FT model based on a deprecated base is rebuilt on the successor.
- **Cost tracking**: fine-tuned model calls are tagged distinctly in [ADR-0033](0033-cost-model-methodology.md)'s `CostTracker` — `llm_cost_usd_total{provider="openai",model="ft:...",use_case="..."}`.

### Artefacts

- `sportlegion_ai/training/` — data preparation scripts, PII sanitiser, JSONL builders.
- `sportlegion_ai/training/datasets/{intent}/{version}.jsonl.age` — age-encrypted training data archives.
- `sportlegion_ai/training/evals/{intent}/` — regression sets, golden references, scoring functions.
- `docs/ai-fine-tuning.md` — reader-friendly map of the FT programme, current active FT models, rollback history.
- Grafana dashboard `sportlegion-ai-ft.json` — FT model vs. base comparison metrics, cost delta, rollback events, fallback-triggered counts.

## Consequences

**Easier:**

- Intents where base models chronically miss the brand voice gain a structural solution.
- Cost of the Safety Reviewer ([ADR-0028](0028-multi-agent-role-decomposition.md)) becomes a tuneable parameter once a valid FT replacement is proven.
- PII protection in training is codified, not left to memory.
- Regression gate makes "we fine-tuned and shipped" a meaningful claim, not a hand-wave.

**Harder:**

- Fine-tuned models are additional operational surface: separate monitoring, separate retraining cadence, separate fallback path.
- Eval set maintenance is ongoing work — stale regression cases produce false assurance.
- OpenAI lock-in is a real coupling; the `ai_ft_fallback_used_total` alert is a reminder that our multi-provider story ([ADR-0024](0024-multi-provider-chat-model-router.md)) is partially compromised for the affected intents.
- PII scrubbing mistakes are irreversible once the model is trained. Discipline in the sanitiser and in the human spot-check is load-bearing.

## Alternatives considered

### No fine-tuning, ever

Safer, cheaper, simpler — and leaves on the floor the cost savings of substituting an expensive model with a cheap FT one, plus the voice-consistency gains. Rejected as overly conservative; the ADR's gates make FT cautious rather than forbidden.

### Fine-tuning on every provider that supports it (Anthropic Constitutional AI, Gemini FT)

Multiplies the operational surface and the regression-gate work. Rejected for the same reason [ADR-0024](0024-multi-provider-chat-model-router.md) limits the provider set: the cost of breadth exceeds the benefit at the reference deployment's scale.

### LoRA / adapter-based fine-tuning on open-weight models (Llama, Mistral)

Removes OpenAI lock-in. Adds self-hosted GPU operational burden, worse baseline quality compared to frontier closed models, and a new deployment surface that doesn't yet exist in our stack. Plausible future step; not the MVP answer.

### Fine-tuning without a mandatory eval gate

Fastest path from dataset to production. Highest risk of silent regression. Rejected — the gate is the reason this ADR exists.
