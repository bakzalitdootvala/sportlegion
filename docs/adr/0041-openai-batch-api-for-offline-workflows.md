# 0041. OpenAI Batch API for offline workflows

- **Status:** Proposed
- **Date:** 2026-04-21
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-21 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

OpenAI's Batch API accepts jobs of up to 50 000 requests, returns results within a 24-hour SLA, and costs **50% less** than the equivalent sync-API calls on both input and output tokens. The mechanics are straightforward: upload a JSONL file of requests, poll the batch status, download a JSONL of responses on completion.

The economic case is obvious for any flow that tolerates 24-hour turnaround. In SportLegion, multiple flows do — they are precisely the flows that live behind the RabbitMQ event bus ([ADR-0017](0017-rabbitmq-event-bus.md)) rather than the synchronous request path. Leaving 50% savings on the floor for ingestion and offline evaluations is cost inefficiency without corresponding benefit.

What this ADR fixes: the concrete scope (which flows use batch, which stay on sync), integration with the event bus, cost accounting, and the SLA-miss handling that prevents a stuck batch from blocking a user-facing feature indirectly.

## Decision

### Flows that use the Batch API

- **AI document ingestion** ([DESIGN §Continuous AI ingestion](../DESIGN.md)). An admin uploads a document, the booking service publishes `ai.document.uploaded` to RabbitMQ, the AI worker processes it. Moderation, chunking, and embedding calls for a single document can be submitted as a batch to the Batch API. Admin does not wait in the UI — they poll the document's status, or subscribe via SSE. A 1–2 hour turnaround is entirely acceptable here; the payoff is 50% of the ingestion cost.
- **Canned-response pre-computation.** Frequent questions per intent (the top-N by volume from analytics per [ADR-0035](0035-analytics-boundary-cdc.md)) are batched nightly through the full RAG pipeline, their answers stored in an `ai_canned_responses` table keyed by normalised-question hash. The RAG pipeline at request time checks this cache before routing; a hit returns the cached answer with fresh timestamp stamping. Cache invalidation on corpus update.
- **Regression evaluation suite** ([ADR-0040](0040-fine-tuning-strategy.md), [ADR-0044](0044-admin-panel-sqladmin-mvp.md) admin workflows). 100-1000 test cases run during a scheduled CI job (not per-PR) comparing candidate prompts / routing rules / FT models to baseline. Batch saves 50% on what is otherwise a substantial fixed cost per evaluation cycle.
- **Monthly corpus re-embedding.** When the embedding model version changes or the embedding strategy is tuned, the full corpus is re-embedded. Thousands of chunks through the embedding API — a classic batch candidate.
- **Per-intent drift evaluation.** A weekly batch that re-scores a sample of recent real user queries against their produced answers, surfacing quality regressions before users complain.

### Flows that stay on synchronous API

- **Real-time user AI queries** — 24h is incompatible with a user-facing assistant.
- **Router decisions** ([ADR-0024](0024-multi-provider-chat-model-router.md)) — must be sub-second.
- **Safety-reviewer calls** ([ADR-0028](0028-multi-agent-role-decomposition.md)) — inside the user-facing synthesis loop.
- **Any query whose answer is consumed interactively** — staff interface, admin chat, etc.

### Event-bus integration

Three new events on the `sportlegion.events` exchange ([ADR-0017](0017-rabbitmq-event-bus.md)):

| Routing key | Payload | Consumer |
| --- | --- | --- |
| `ai.batch.submitted` | `{batch_id, purpose, request_count, estimated_cost_usd, submitted_at}` | `ai_batches` audit table writer |
| `ai.batch.completed` | `{batch_id, purpose, output_location, success_count, failure_count, completed_at}` | Per-purpose consumers: ingestion, canned-response writer, eval report |
| `ai.batch.failed` | `{batch_id, purpose, error_code, error_message, failed_at}` | Alerting + per-purpose retry planner |

A new table `ai_batches` tracks batch lifecycle:

```sql
CREATE TABLE ai_batches (
    id uuid PRIMARY KEY DEFAULT uuid7(),
    openai_batch_id text UNIQUE NOT NULL,
    purpose text NOT NULL,              -- 'ingestion' | 'canned_response' | 'eval' | 'reembedding' | 'drift_eval'
    request_count int NOT NULL,
    submitted_at timestamptz NOT NULL,
    completed_at timestamptz,
    status text NOT NULL,               -- 'submitted' | 'in_progress' | 'completed' | 'failed' | 'retried_sync'
    success_count int,
    failure_count int,
    sla_exceeded boolean DEFAULT false,
    estimated_cost_usd numeric,
    actual_cost_usd numeric,
    input_file_ref text NOT NULL,
    output_file_ref text,
    error_message text
);

CREATE INDEX idx_ai_batches_status ON ai_batches(status) WHERE status IN ('submitted', 'in_progress');
```

### Producer-side flow

`sportlegion_ai/batch/submitter.py`:

1. Accepts a list of prepared `BatchRequest` objects.
2. Writes the JSONL to object storage (MinIO).
3. Submits to OpenAI's batch endpoint, receiving `batch_id`.
4. Inserts `ai_batches` row, status `submitted`.
5. Publishes `ai.batch.submitted` event.

### Consumer-side flow

A Celery Beat job polls OpenAI every 5 minutes for all `ai_batches` rows with status `submitted` or `in_progress`:

- Status `completed` → downloads output JSONL, publishes `ai.batch.completed`.
- Status `failed` → publishes `ai.batch.failed`.
- Status `in_progress` → updates row timestamp only.

Per-purpose consumers listen for `ai.batch.completed` and act: the ingestion consumer writes chunks to Qdrant; the canned-response consumer writes to the cache table; the eval consumer produces a report.

### SLA-miss handling

OpenAI promises 24h but does not guarantee. A batch in `in_progress` at 24h from submission triggers:

1. Prometheus alert `ai_batch_sla_exceeded_total` — warning level (one alert is noise; a rising trend is a signal).
2. **Automatic retry policy** per purpose:
   - **Ingestion**: abandon the batch (mark `retried_sync`), re-submit the same requests via the synchronous API, one document at a time. Cost: +50% on this specific document. Acceptable because ingestion failures are rare and the document admin will notice regardless.
   - **Canned response / eval / re-embedding / drift**: wait. These flows do not block user-facing features. Alert escalates to "critical" at 48h.
3. **Audit trail**: `ai_batches.sla_exceeded = true`, `status = retried_sync` or remains `in_progress`. Reconciliation job counts these monthly.

### Cost tracking

`CostTracker` ([ADR-0024](0024-multi-provider-chat-model-router.md)) gains a `mode` label: `sync` vs `batch`. Expected at scale: batch mode dominates the `ingestion`, `canned_response`, and `eval` purposes, translating to line-item savings in [docs/cost-model.md](../cost-model.md).

New metrics:

- `llm_tokens_total{provider="openai", mode, purpose}` — counter.
- `llm_cost_usd_total{provider="openai", mode, purpose}` — counter.
- `ai_batch_duration_seconds{purpose}` — histogram.
- `ai_batch_sla_exceeded_total{purpose}` — counter.

Monthly reconciliation per [ADR-0033](0033-cost-model-methodology.md): the savings claimed by batch mode must reconcile with the OpenAI invoice. A discrepancy > 5% triggers investigation.

### Observability artefacts

- Grafana dashboard `batch-workflows.json` — submitted / completed / failed counts per purpose, latency distribution, SLA-compliance rate, cost savings ratio.
- Alert rules in `ops/alertmanager/batch_alerts.yaml`.

## Consequences

**Easier:**

- Ingestion cost drops ~50% on OpenAI calls. At Launch / Growth scale this is meaningful budget.
- Evaluation-suite cost is no longer a reason to run fewer evals.
- Canned-response pre-compute makes the hot path faster for common questions — near-zero-cost cache hits.
- Re-embedding a full corpus becomes practical without a dedicated budget fight.

**Harder:**

- Dual sync / batch code paths per use case. The code for "call OpenAI" now has two shapes.
- SLA-miss handling is real work. "Retry on sync" is not free; if it fires often the economics flip.
- Ingestion is visibly slower for admins. Needs a clear UI signal ("your document will be indexed within a few hours"); else support requests.
- Monthly reconciliation must actually verify the savings are materialising. Without it, drift between model-estimated batch savings and actual invoice is unobservable.

## Alternatives considered

### Stay on sync API only

Cheapest to implement, most expensive to operate. Rejected — the 50% savings on offline flows are direct money, not theoretical.

### Use batch API for all offline flows automatically, no scope decision

Some "offline" flows have tighter deadlines than others (per-intent drift eval is nice within 24h; nightly canned-response rebuild is comfortable at 24h+). The scope decision in this ADR is not bureaucracy — it's the grounds for the SLA-miss policy per purpose.

### Maintain our own job queue with longer batching semantics (batch-of-batches)

Over-engineered. The Batch API already gives us all the batching we need; our own queue would add a layer for no benefit.

### Batch API on providers other than OpenAI

Anthropic has a similar feature (Message Batches API), Gemini has async batch predictions. The per-provider integration cost is non-trivial. Starting with OpenAI (where most of our cost sits, per [docs/cost-model.md](../cost-model.md) blended distribution) captures the 80% case. Adding Anthropic or Gemini batch support is a natural follow-up ADR if the flow sizes warrant.
