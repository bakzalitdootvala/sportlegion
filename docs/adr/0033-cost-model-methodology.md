# 0033. Cost model methodology

- **Status:** Proposed
- **Date:** 2026-04-16
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-16 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The system spans five LLM providers, three continents of infrastructure, managed edge (Cloudflare), a self-hosted observability stack, and multiple data stores. Cost is distributed across many line items in many billing systems. Without a unified cost model:

- "Is the architecture affordable?" has no answer.
- "What is the cost per booking?" cannot be computed.
- Cost regressions (a new feature that triples LLM spend) are invisible until the monthly invoice arrives.
- Trade-off discussions — "should we cache this for an extra hour?" — happen without numerical grounding.

Treating cost as a first-class metric — alongside latency and availability — is part of operating a system rather than merely running it. This ADR defines the *methodology* — what is measured, how, and where the numbers live. The concrete numbers themselves live in [docs/cost-model.md](../cost-model.md) and are revised as billing data accumulates.

## Decision

### Categories and scope

Cost is tracked in two axes: **fixed vs variable** and **category**.

**Fixed / recurring monthly.**

- Infrastructure — hosts per [ADR-0031](0031-active-active-application-deployment.md) (compute, disk, network), object storage baseline.
- Network egress — cross-region Postgres replication traffic, backup upload, Cloudflare origin pulls.
- Edge — Cloudflare plan tier, WAF rules, LB with geo-steering, Zero-Trust Access seats.
- Observability — Prometheus TSDB storage, Loki retention, Jaeger retention, Langfuse seats, managed Grafana if used.
- Shared infrastructure — RabbitMQ, shared Redis replication cluster.

**Variable / per-request.**

- LLM API calls per provider per model, split into input / output / cached input tokens (see [ADR-0023](0023-prompt-construction-order-and-caching.md) for why cached is a separate category).
- OpenAI embeddings (ingestion-time only, per document update).
- Qdrant queries (negligible if self-hosted; metered if managed).
- Object storage operations — per-put (uploads, backups), per-get (downloads for AI ingestion), per-byte-stored-per-month.
- Payment provider fees (per-transaction, once real providers are live).

### Unit economics

Cost per unit of business value. Three units are tracked:

1. **Cost per completed booking.** `(sum of fixed monthly cost + sum of variable cost for bookings that month) / count of COMPLETED bookings`. This is the dollars-out-the-door number for the core product.
2. **Cost per AI query.** `(LLM API cost + AI service infra share) / count of AI queries`. This is the cost of running the assistant and the number that has to stay reasonable against query volume.
3. **Cost per DAU.** `(total monthly cost) / average DAU`. This is the per-user economics, which is what stakeholders ask about first.

### Scenario modeling

Three scales computed explicitly in [cost-model.md](../cost-model.md):

| Scenario | DAU | Bookings/mo | AI queries/mo |
| --- | --- | --- | --- |
| **Baseline** | 0-100 | 10-50 | 100-500 |
| **Launch** | 1 000 | 5 000 | 10 000 |
| **Growth** | 10 000 | 50 000 | 100 000 |

Each scenario has a full breakdown across categories above, with assumptions explicit (hours cached per Anthropic call, average tokens per AI query, routing distribution across providers, etc.). Assumptions are the thing that changes; numbers are recomputed when assumptions do.

### Sources of truth

No central billing aggregator exists by default; each provider publishes its own. The model pulls from:

- Per-provider billing APIs (OpenAI `usage`, Anthropic billing, Google billing, DeepSeek, xAI).
- Cloudflare analytics API (LB requests, WAF events, bandwidth).
- Self-hosted resource utilisation (Prometheus gauge metrics on compute, disk, network).
- The [ADR-0024](0024-multi-provider-chat-model-router.md) `CostTracker` callback, which attaches per-request dollar estimates to every LLM call before the provider bill even lands.
- Payment provider fee reports once providers are live.

Monthly **reconciliation**: `CostTracker`-estimated LLM cost vs actual provider billing. Discrepancies >5% are an investigation item; the model's pricing table is the likely drift point (providers adjust prices; the model must follow).

### Artefacts

- [docs/cost-model.md](../cost-model.md) — scenario tables, unit economics, month-over-month actuals tracking.
- Grafana dashboard `sportlegion-cost.json` — current-month spend per category, burn rate vs budget, forecast-to-month-end.
- Prometheus recording rules `ops/prometheus/cost_rules.yaml` — per-category cost rates and aggregates.
- Per-provider CostTracker sinks in `sportlegion_ai/observability/cost.py` (to be implemented in Phase 6).

### Budget and alerts

Monthly budget is set per-category in `ops/config/budgets.yaml`:

- Soft alert at 80% of category budget — Slack/Telegram notification, not paging.
- Hard alert at 100% — paging, circuit breaker opens on the affected provider class, fallback routes activate.
- Budget review is quarterly, or immediately when a category exceeds budget.

The dollar ceiling is per-category, not global. A spike in LLM spend does not trigger an infrastructure alert; an infrastructure spike does not trigger an LLM alert. This keeps the signals attributable.

### Cost-optimisation levers

Documented explicitly so the on-call knows which knob to turn when a cost alert fires:

- **LLM cache hit ratio dropped** — check [ADR-0023](0023-prompt-construction-order-and-caching.md) `PromptBuilder` has not been bypassed.
- **Provider mix shifted toward expensive models** — check [ADR-0024](0024-multi-provider-chat-model-router.md) decision matrix; router may be mis-classifying.
- **Availability-cache TTL too short** — see [ADR-0008](0008-timing-and-ttl-constants.md) invariants before changing.
- **Loki / Jaeger retention excessive** — review retention policy, cold-storage candidate data.
- **Object storage growth** — old document versions (per [ADR-0010](0010-external-id-catalog-import.md)) archivable to cold tier.
- **Cross-region egress high** — caused by read-replica patterns ([ADR-0019](0019-postgres-ha-patroni-etcd.md)); acceptable cost, document baseline.

### Baseline-scale disclaimer

At current scale (zero production traffic), the cost model is primarily *methodology* — the numbers in [cost-model.md](../cost-model.md) are computed from provider pricing tables, not observed bills. This is called out explicitly: the Launch and Growth columns are forecasts with named assumptions, not historical data. Once real traffic produces real bills, the tables are reconciled and the assumptions are corrected.

## Consequences

**Easier:**

- A cost regression in a feature PR is visible before production billing surprises.
- Trade-off conversations ("should we raise the cache TTL?") are grounded in dollar numbers, not intuition.
- "The multi-provider AI system runs within budget" becomes a claim backed by per-category numbers rather than an impression.
- Reconciliation between estimated and actual spend catches model drift early.

**Harder:**

- Provider pricing changes regularly; the cost model must be actively maintained.
- Categorisation requires discipline — "infra" and "observability" overlap on a host running both app and Grafana.
- Small-scale numbers have large error bars; don't over-read monthly variance at low volume.
- Multi-currency complications once real commerce starts (FX reporting, not in model scope).

## Alternatives considered

### Track only the total monthly spend

Simpler. Hides attribution: a doubling of monthly spend with no category breakdown produces "why" with no answer. Rejected because the per-category view is what makes the data actionable.

### Use a third-party cloud cost management tool (Vantage, CloudZero, OpenCost)

Real value at scale. Overkill for a deployment with no multi-account hierarchy to manage. The approach here — read billing APIs, aggregate in Prometheus, visualise in Grafana — matches what those tools do internally and remains swap-in compatible if a commercial deployment wants the turnkey option.

### Model cost only for variable (LLM) spend; ignore fixed infra

Attractive because variable is the scarier line item. Fails the unit-economics goal: per-booking cost cannot be computed without the fixed share. Full model is needed.

### Defer cost modelling until there is real traffic

Reasonable if the system were pre-architecture. At current state — 31 ADRs, multi-region active-active, five LLM providers — the design itself implies a cost structure that deserves to be made explicit before it surprises anyone at launch.
