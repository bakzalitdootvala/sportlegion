# Cost model

**Language:** English · [Русский](cost-model.ru.md)

> Companion to [ADR-0033](adr/0033-cost-model-methodology.md). Methodology (what is measured, how) lives in the ADR; numbers live here. This document is a forecast during the pre-production period; columns marked *forecast* use provider pricing tables and named assumptions, not historical bills. Columns marked *actual* are reconciled against real provider invoices.

## Scenarios

| | Baseline (current) | Launch | Growth |
| --- | --- | --- | --- |
| DAU | 0–100 | 1 000 | 10 000 |
| Bookings / month | 10–50 | 5 000 | 50 000 |
| AI queries / month | 100–500 | 10 000 | 100 000 |
| Cache hit ratio (LLM static prefix) | assumed 70% | assumed 80% | assumed 85% |

## Assumptions used in the forecasts below

- **LLM call shape.** Average AI query: 4 000 input tokens (system + tools + RAG context) of which 75% cacheable in steady state, 400 output tokens. Router call: 800 tokens input, 200 tokens output on a small model.
- **Router distribution (August 2026 mix).** 50% of queries routed to DeepSeek V4-Flash / Gemini 3.5 Flash-Lite / GPT-5.6 Luna (cheap, sub-cent per call), 30% to the Gemini 3.6 Flash / GPT-5.6 Terra class, 15% to Claude Sonnet 5 / GPT-5.6 Sol for synthesis, 5% to Claude Opus 5 for safety-tier-3 contraindication queries.
- **Embedding cost.** One-time per document-upload; 20 new/updated documents per month baseline, 500 tokens each.
- **Host sizing for active-active**: three **8-vCPU / 32-GB / 400-GB-NVMe / 32-TB-bandwidth** hosts in **EU / US / IN**, per [ADR-0086](adr/0086-capacity-planning-baseline.md), which is the canonical hardware baseline.
- **Cloudflare plan.** Pro tier with LB ($15/mo per LB + bandwidth) and Zero-Trust Access (free for ≤ 50 users).
- **Observability retention.** Prometheus 14 days, Loki 30 days, Jaeger 7 days, Langfuse 30 days.

## Fixed / monthly (all scenarios — these are capacity costs, not traffic-proportional)

| Category | Item | Baseline / Launch | Growth |
| --- | --- | --- | --- |
| Infrastructure | 3× **Hostinger KVM 8** (8 vCPU / 32 GB / 400 GB NVMe / 32 TB) per [ADR-0086](adr/0086-capacity-planning-baseline.md) | **$150** | **$150** (same sizing) |
| Network | Cross-region egress (Postgres replication + backup) | $30 | $100 |
| Object storage | MinIO self-hosted on primary host | $0 (colocated) | $5 (tier for backups) |
| Cloudflare | Pro plan + LB + WAF + Zero Trust | $45 | $65 (more LB requests) |
| Observability | Prometheus/Loki/Jaeger self-hosted | $0 (colocated) | $0 |
| Observability | Langfuse (cloud, hobby tier) | $0 | $59 (team tier at Growth scale) |
| Shared Redis replication | Across 3 regions | $15 | $45 |
| RabbitMQ | Self-hosted on primary | $0 | $0 |
| **Fixed monthly subtotal** | | **~$240** | **~$424** |

**Note on the infrastructure line.** The hardware baseline in [ADR-0086](adr/0086-capacity-planning-baseline.md) — 8 vCPU / 32 GB / 400 GB NVMe / 32 TB bandwidth — is not an abstract target: it is **Hostinger's KVM 8 plan, specification for specification**. The provider is fixed by [ADR-0118](adr/0118-terraform-third-party-iac.md) and [ADR-0112](adr/0112-host-hardening-firewall-docker.md); this line prices what those ADRs already committed to.

- **All three regions come from one provider.** Hostinger's VPS footprint covers the EU, the USA and **India (two Mumbai data centres)**, so the EU / US / IN triad of [ADR-0087](adr/0087-multi-region-data-residency.md) is satisfiable without splitting across vendors. That matters beyond convenience: one provider means one API surface, one support path, one billing currency, and identical instance behaviour across the three quorum members that [ADR-0079](adr/0079-rabbitmq-topology.md) and [ADR-0088](adr/0088-synchronous-replication-postgres.md) stretch between.
- **Bandwidth is included, not metered.** 32 TB/month per instance ships with the plan, which is why the cross-region egress line above is an allowance for overage rather than a per-GB charge. Postgres WAL streaming, quorum-queue replication and MinIO site replication all run inside it at reference scale.
- **The $150 assumes a committed term.** KVM 8 renews at roughly **$50/month** on a long commitment and lists at roughly **$78/month**, so three hosts land between **$150 and $234** depending on term. The table uses the committed-term figure; the sensitivity is named here rather than hidden, because a month-to-month deployment costs about 55% more on this line.

## Variable / traffic-proportional (monthly at target volume)

### LLM spend at each scenario

Prices as of **August 2026** per provider's published rates, per million tokens:

| Provider / model | Input | Output | Cached input | Notes |
| --- | --- | --- | --- | --- |
| OpenAI `gpt-5.6-sol` | $5.00 | $30.00 | $0.50 | Frontier tier (family launched 9 Jul 2026). 1.05M context. Above 272k input the $10 / $45 rate applies to the **whole request**, so a 273k prompt costs double a 271k one |
| OpenAI `gpt-5.6-terra` | $2.00 | $12.00 | $0.20 | Balanced production tier; 1.05M context |
| OpenAI `gpt-5.6-luna` | $0.20 | $1.20 | $0.02 | Volume tier; 1.05M context |
| Anthropic Claude Fable 5 | $10.00 | $50.00 | $1.00 (read) / $12.50 (5-min write) / $20.00 (1-h write) | Top creative tier, 1M context; not routed to here |
| Anthropic Claude Opus 5 | $5.00 | $25.00 | $0.50 (read) | 1M context, flat across the window. Safety-critical queries |
| Anthropic Claude Sonnet 5 | **$2.00** → $3.00 | **$10.00** → $15.00 | 10% of input | Synthesis tier, 1M context flat. Introductory rate holds **through 31 Aug 2026**, then $3 / $15 — see the note below |
| Anthropic Claude Haiku 4.5 | $1.00 | $5.00 | $0.10 (read) | Router classifier; 200k context |
| Google Gemini 3.1 Pro | $2.00 | $12.00 | (implicit cache) | 1M context; >200k input charged $4 / output $18 |
| Google Gemini 3.6 Flash | $1.50 | $7.50 | (implicit cache, up to −90%) | Synthesis tier; 1M context |
| Google Gemini 3.5 Flash-Lite | $0.30 | $2.50 | (implicit cache) | Cheap classifier; 1M context |
| DeepSeek V4-Pro | $0.435 | $0.87 | $0.003625 | 1M context, flat. Cache hits are two orders of magnitude below cache-miss input |
| DeepSeek V4-Flash | $0.14 | $0.28 | $0.0028 | Sub-cent classifier / synthesis; 1M context, flat |
| xAI Grok 4.5 | $2.00 | $6.00 | — | Premium reasoning; 500k context |
| xAI Grok 4.3 | $1.25 | $2.50 | $0.20 | General-purpose tier, 1M context. Above 200k: $2.50 / $5.00, cache read $0.40 |
| OpenAI `text-embedding-3-large` | $0.13 | — | — | Embeddings (MRL-truncatable, ADR-0051) |
| OpenAI GPT-Transcribe | $0.0045 / min audio | — | — | Voice transcription (ADR-0060) |

Numbers are indicative; the reconciliation job in `sportlegion_ai/observability/cost.py` (Phase 6) pulls actual published prices and updates this table. **Batch endpoint** runs at 50% of standard pricing with a 24-hour SLA per [ADR-0041](adr/0041-openai-batch-api-for-offline-workflows.md); on Anthropic, batch and cache discounts **stack**, so a cached input token in a batch job costs 5% of list.

**Two items with a date on them, tracked so they cannot expire silently:**

- **Sonnet 5's introductory rate ends 31 August 2026** and the model becomes 50% more expensive on both input and output. Sonnet 5 carries the synthesis tier, which is 15% of query volume, so the blended per-query cost rises by roughly 5% on that date with no change on our side. The September reconciliation report is where this must appear as an expected delta, not a surprise.
- **OpenAI's cached-input rate is 10% of input across the 5.6 family.** The $0.20 and $0.02 figures for Terra and Luna are that rule applied, not separately published numbers — if OpenAI ever prices caching per-tier, these two cells are the first to check.

**Context window does not discriminate between providers.** Opus 5, Sonnet 5, Gemini 3.1 Pro, Grok 4.3, both DeepSeek tiers and all three GPT-5.6 models sit at 1M or just above. The long-context decision variable is instead **how each provider prices the top of that window** — Gemini Pro $4 / $18 above 200k, Grok 4.3 $2.50 / $5.00 above 200k, GPT-5.6 Sol $10 / $45 charged on the entire request above 272k, against Claude and DeepSeek flat throughout. [ADR-0024](adr/0024-multi-provider-chat-model-router.md)'s long-context routing rule is derived from that, not from window size.

#### Baseline scenario (500 AI queries / month, 70% cache hit)

- Router (Haiku 4.5, 500 calls, 800 in / 200 out): 500 × (800 × $1.00 + 200 × $5.00) / 1M = **~$0.90**
- Answer (50% DeepSeek V4-Flash / Gemini 3.5 Flash-Lite / GPT-5.6 Luna, 30% Gemini 3.6 Flash / GPT-5.6 Terra, 15% Claude Sonnet 5 / GPT-5.6 Sol, 5% Claude Opus 5): blended ~$0.005 per query at 70% cache hit on the prefix.
  - 500 × $0.005 = **~$2.50**
- Embedding (ingestion, 20 docs × 500 tokens @ `text-embedding-3-large` $0.13/M): **~$0.0013**

**LLM subtotal: ~$3.50 / month** at baseline scale. The interesting number at this scale is the fixed cost, not the variable.

#### Launch scenario (10 000 AI queries / month, 80% cache hit)

- Router: 10 000 × ~$0.0014 = **~$14**
- Answer (same distribution): blended ~$0.0024 with 80% cache savings.
  - 10 000 × $0.0024 = **~$24**
- Embedding: ~$0.02

**LLM subtotal: ~$40 / month** at launch scale.

#### Growth scenario (100 000 AI queries / month, 85% cache hit)

- Router: ~$140
- Answer: ~$190 with higher cache efficiency and more traffic on cheap models
- Embedding: ~$0.20

**LLM subtotal: ~$330 / month** at growth scale.

### Payment provider fees (once live)

Stripe: 2.9% + $0.30 per transaction (EU: 1.5% + €0.25; SEPA Direct Debit ~€0.35 flat). Razorpay: 1.5% IN-domestic. Cashfree: ~1.75% IN-domestic (secondary/failover).

Not in MVP subtotal (mock provider only in current phase).

### Object storage traffic

Per document upload ~500 KB average. Baseline: negligible. Launch: ~10 GB/mo storage, ~$0.25. Growth: ~100 GB/mo, ~$2.50.

## Consolidated monthly cost

| | Baseline | Launch | Growth |
| --- | --- | --- | --- |
| Fixed | $240 | $240 | $424 |
| LLM | $3 | $40 | $330 |
| Object storage | $0 | $0.25 | $2.50 |
| Payment fees | $0 (mock) | ~$4 500 (at $1 USD effective fee × 4 500 bookings, MVP mix) | ~$45 000 |
| **Total (ex. payment fees)** | **~$243** | **~$280** | **~$757** |
| **Total (inc. payment fees, scaled)** | ~$243 | ~$4 780 | ~$45 757 |

Payment fees dominate at launch scale and onward; they are a pass-through cost (priced into the service fee), not an operational burden — noted here for completeness, excluded from operational cost analysis.

## Unit economics (excluding payment fees)

| | Baseline | Launch | Growth |
| --- | --- | --- | --- |
| Monthly cost (ops only) | $243 | $280 | $757 |
| Cost per completed booking | $4.86 (50 bookings) | $0.056 | $0.015 |
| Cost per AI query | $0.49 (500 queries) | $0.028 | $0.008 |
| Cost per DAU | $2.43 (100 DAU) | $0.28 | $0.076 |

Unit cost drops sharply with scale — fixed-cost amortisation. At Growth scale, per-booking cost of ~1.5¢ (plus payment fees) is comfortably within expected margins for a sport-booking platform.

## Cost optimisation order (when a category alerts)

Listed roughly in order of "easiest first":

1. **LLM cache hit ratio** — verify `PromptBuilder` compliance per [ADR-0023](adr/0023-prompt-construction-order-and-caching.md). A hit-ratio regression is usually a new node that is bypassing the builder.
2. **Model routing distribution** — check [ADR-0024](adr/0024-multi-provider-chat-model-router.md) decision matrix against actual routing logs. A cheap intent getting routed to Claude is a classification bug.
3. **Availability-cache TTL** — [ADR-0008](adr/0008-timing-and-ttl-constants.md) names the invariants; do not violate them.
4. **Observability retention** — tighten Prometheus local retention, move history to remote storage, cold-tier older Loki data.
5. **Object storage** — archive old document versions per [ADR-0010](adr/0010-external-id-catalog-import.md) versioning.
6. **Cross-region egress** — confirm replication pattern is not over-shipping; inspect WAL traffic.

## Reconciliation cadence

Monthly. On the 5th of each month, a one-page reconciliation report is written to `docs/cost-model-reconciliation/YYYY-MM.md` comparing:

- Forecast per this document.
- `CostTracker` (ADR-0024) estimates from Prometheus.
- Actual provider bills.

Discrepancies > 5% between estimate and actual trigger a row in the report explaining the drift and updating the assumptions.

## Related

- [ADR-0033](adr/0033-cost-model-methodology.md) — methodology.
- [ADR-0024](adr/0024-multi-provider-chat-model-router.md) — CostTracker callback source.
- [ADR-0023](adr/0023-prompt-construction-order-and-caching.md) — cache-hit-ratio dependency.
- [ADR-0031](adr/0031-active-active-application-deployment.md) — infrastructure cost profile.
