# sportlegion_ai

> RAG assistant — three-agent LangGraph pipeline, multi-provider LLM router, Qdrant vector store, wearables-aware reasoning.

**Language:** English · [Русский](README.ru.md)

## 1. Purpose and bounded context

`sportlegion_ai` is the **conversational and recommendation brain** of the platform. It owns the LangGraph state-graph pipeline that powers user-facing chat (via `sportlegion_bot`), the recommendation engine that suggests sessions and programmes, the wearable-data interpretation layer, and the offline batch workloads that prepare embeddings and few-shot examples.

Bounded context covers:

- **RAG pipeline.** Three-agent role decomposition (retriever → reasoner → critic) implemented as a LangGraph `StateGraph` (per [ADR-0016](../docs/adr/0016-rag-as-langgraph-stategraph.md), [ADR-0022](../docs/adr/0022-langchain-langgraph-role-split.md), [ADR-0028](../docs/adr/0028-multi-agent-role-decomposition.md)).
- **Multi-provider LLM router.** Anthropic / OpenAI / regional providers routed by capability, latency, cost, and per-tenant policy (per [ADR-0024](../docs/adr/0024-multi-provider-chat-model-router.md), [ADR-0049](../docs/adr/0049-ai-model-version-pinning.md)).
- **Vector retrieval.** Qdrant for embedding search, per-tenant collections, hybrid retrieval with BM25 fallback (per [ADR-0051](../docs/adr/0051-qdrant-usage-patterns.md)).
- **Reranking.** Cohere Rerank as primary, BGE-Reranker self-hosted as fallback (per [ADR-0043](../docs/adr/0043-reranker-cohere-with-bge-fallback.md)).
- **Tool calling and skills.** Bookings, schedules, wearable summaries exposed as skills (per [ADR-0026](../docs/adr/0026-tool-calling-scope-and-injection-defense.md), [ADR-0052](../docs/adr/0052-ai-skills-above-tools.md)).
- **Wearables ingestion.** Strava, Garmin, WHOOP, Polar via OAuth; activity and recovery data fed into the reasoning context (per [ADR-0064](../docs/adr/0064-wearables-integration.md)).
- **Workout programming.** Structured sets / reps / RPE / tempo programmes authored by trainers, executed against user history (per [ADR-0065](../docs/adr/0065-workout-programming-model.md)).
- **Multimodal.** Image and document inputs (medical certificates, training plans) processed via OCR baseline and cloud-vision fallback (per [ADR-0042](../docs/adr/0042-ocr-tesseract-baseline-cloud-fallback.md), [ADR-0060](../docs/adr/0060-multimodal-ai-capabilities.md)).
- **Prompt lifecycle.** Versioned prompts with promotion gates, structured outputs by default (per [ADR-0023](../docs/adr/0023-prompt-construction-order-and-caching.md), [ADR-0025](../docs/adr/0025-structured-output-default.md), [ADR-0048](../docs/adr/0048-prompt-versioning-and-lifecycle.md)).
- **Offline workloads.** OpenAI Batch API for non-interactive jobs (per [ADR-0041](../docs/adr/0041-openai-batch-api-for-offline-workflows.md)); fine-tuning strategy per [ADR-0040](../docs/adr/0040-fine-tuning-strategy.md).

Out of scope: messenger transport (`sportlegion_bot`), booking transactions (`sportlegion_booking`), notification delivery (`sportlegion_notifications`).

## 2. Public surface

### REST API

Versioned under `/api/v1/...`, contract in `docs/openapi/ai.yaml`:

- `/api/v1/conversations/...` — start, continue, summarise a conversation; streaming responses via SSE.
- `/api/v1/recommendations/...` — pull-mode recommendations for sessions, classes, programmes.
- `/api/v1/embeddings/...` — embedding generation for downstream use (admin / internal).
- `/api/v1/wearables/...` — OAuth callback, manual sync trigger, summary endpoints.
- `/api/v1/skills/...` — skill registry introspection (which skills are available for which tenant).

All endpoints require service JWT (per [ADR-0080](../docs/adr/0080-service-to-service-auth.md)) — the AI service is not exposed to end users directly; `sportlegion_bot` and the future web frontend are the only callers.

### Events published

Published to topic exchange `sportlegion.ai.events`:

- `ai.recommendation_generated.v1` — pre-computed recommendation ready for delivery.
- `ai.recommendation_accepted.v1` — user accepted, may trigger auto-booking in `sportlegion_booking`.
- `ai.conversation_summarised.v1` — long-conversation summary for `sportlegion_warehouse`.
- `ai.wearable_anomaly_detected.v1` — recovery / overtraining signal worth notifying the user about.
- `ai.skill_invoked.v1` — audit event for tool-calling activity.

### Events consumed

- From `sportlegion.bot.events`: `bot.message_received.v1` — entry point of the conversational pipeline (where the bot defers reasoning to the AI service).
- From `sportlegion.booking.events`: `booking.completed.v1` — feeds the user's training history.
- From `sportlegion.warehouse.events`: `warehouse.feature_view_updated.v1` — triggers recommendation cache refresh.

### Real-time channels

Server-Sent Events under `/api/v1/conversations/{id}/stream` for streaming token output to the caller (typically `sportlegion_bot`'s long-running request handler). No WebSocket — the AI service is request/response with streaming responses.

## 3. Dependencies

### Internal dependencies

- **No relational store.** This service owns no database, per [ADR-0072](../docs/adr/0072-database-per-service.md). Prompts and few-shot packs are versioned files in this repository ([ADR-0048](../docs/adr/0048-prompt-versioning-and-lifecycle.md), [ADR-0027](../docs/adr/0027-few-shot-examples-as-versioned-files.md)); conversation state lives in Redis; anything that needs durable rows belongs to the service that owns them and is reached over its API.
- **Qdrant** — vector store for RAG corpus, per-tenant collections (per [ADR-0051](../docs/adr/0051-qdrant-usage-patterns.md)).
- **Redis (host-local)** — RAG-shared cache (retrieval results, prompt cache hits), per-conversation working memory.
- **RabbitMQ** — publishes AI events, consumes bot/booking/warehouse events.
- **Object storage (MinIO/S3)** — uploaded documents, OCR artifacts, prompt corpus snapshots.
- **HashiCorp Vault** — LLM API keys, OAuth client secrets, wearable provider credentials (per [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — synchronous HTTP for catalog reads, user profile, history.

### External dependencies

- **Anthropic API** (`api.anthropic.com`) — primary LLM provider.
- **OpenAI API** (`api.openai.com`) — secondary LLM provider, embeddings, OpenAI Batch API for offline workloads.
- **Cohere API** — Rerank as primary reranker.
- **Strava / Garmin / WHOOP / Polar** OAuth APIs for wearable ingestion.
- **Tesseract** (self-hosted) for OCR baseline; cloud vision (Anthropic / OpenAI vision) for fallback.

## 4. Configuration

### Environment variables

Prefix `SPORTLEGION_AI_`, see [sportlegion_ai/config.py](config.py) for the typed schema. Required:

- `REDIS_LOCAL_URL` — RAG cache.
- `RABBITMQ_URL` — AMQP DSN.
- `QDRANT_URL` — vector store.
- `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_ACCESS_KEY_REF`, `OBJECT_STORAGE_SECRET_KEY_REF` — RAG corpus and batch I/O.
- `BOOKING_API_BASE_URL` — upstream catalog reads.
- `COHERE_API_KEY_REF`, `BGE_RERANKER_FALLBACK_URL` — reranking (per [ADR-0043](../docs/adr/0043-reranker-cohere-with-bge-fallback.md)).

There is no `DATABASE_URL` — see *Internal dependencies* above. Every setting, required and optional, is listed in [`.env.example`](../.env.example).

### Vault paths

- `secret/sportlegion/ai/llm/anthropic`, `secret/sportlegion/ai/llm/openai` — LLM provider keys.
- `secret/sportlegion/ai/reranker/cohere` — Cohere Rerank key.
- `secret/sportlegion/ai/wearables/strava`, `.../garmin`, `.../whoop`, `.../polar` — OAuth client secrets per provider.
- `secret/sportlegion/ai/qdrant` — Qdrant API key.

No `database/creds/` role: the AI service has no database, so there is nothing for Vault to issue credentials against.

### Feature flags

Read from the central feature-flag store (per [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). AI-relevant flags include `multi_agent_debate_enabled`, `self_rag_critic_loop_enabled`, `human_in_the_loop_required`, `wearables_strava_enabled`, `multimodal_ocr_enabled`, `cohere_rerank_primary`, `bge_rerank_fallback`.

## 5. Local development

### Prerequisites

- Python 3.12 with the project's `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `qdrant`, `minio`, `vault-dev`, `otel-collector`.
- Dev `.env` populated with at least one LLM provider API key (Anthropic recommended).
- For wearable testing: provider sandbox accounts (Strava developer app, etc.).

### Running the service

```bash
docker compose up -d redis rabbitmq qdrant minio vault-dev otel-collector
make ai-corpus-bootstrap
make run svc=ai
```

The service binds to `127.0.0.1:8003`. The first run requires `make ai-corpus-bootstrap` to populate the Qdrant collection from seed corpus; afterwards CDC/event-driven updates keep it fresh.

### Running tests

```bash
make test svc=ai
make test svc=ai type=e2e
```

End-to-end tests use recorded LLM responses (VCR-style) to keep the suite deterministic; `make test svc=ai type=live-llm` runs against real providers and is run nightly only.

### Migrations

None. The AI service has no schema. Its durable artefacts are files under version control (prompts, few-shot packs) and Qdrant collections, which evolve through the create-new / dual-write / cut-over / drop sequence of [ADR-0051](../docs/adr/0051-qdrant-usage-patterns.md) rather than through Alembic.

## 6. SLOs and SLAs

`sportlegion_ai` is a **Tier 2** service (degraded service falls back to non-AI conversational responses in `sportlegion_bot`). Targets per [docs/quality-targets.md](../docs/quality-targets.md):

- Availability: **99.9%**.
- Latency: **first-token p95 ≤2.5 s**, **full-response p95 ≤8 s** for typical conversational turn (LLM provider latency dominates).
- Recommendation generation latency p95: **≤500 ms** (cached; cold path ≤4 s).
- RTO: **≤2 minutes**.
- RPO: **≤5 minutes** for prompt registry; conversation working memory in Redis is best-effort.

## 7. Cross-references

### Related ADRs

RAG and orchestration: [0016](../docs/adr/0016-rag-as-langgraph-stategraph.md), [0022](../docs/adr/0022-langchain-langgraph-role-split.md), [0028](../docs/adr/0028-multi-agent-role-decomposition.md), [0050](../docs/adr/0050-self-rag-critic-loop.md), [0054](../docs/adr/0054-multi-agent-debate.md), [0055](../docs/adr/0055-no-crewai-no-autogen.md), [0069](../docs/adr/0069-human-in-the-loop-interrupt-pattern.md).

LLM and retrieval: [0023](../docs/adr/0023-prompt-construction-order-and-caching.md), [0024](../docs/adr/0024-multi-provider-chat-model-router.md), [0025](../docs/adr/0025-structured-output-default.md), [0027](../docs/adr/0027-few-shot-examples-as-versioned-files.md), [0040](../docs/adr/0040-fine-tuning-strategy.md), [0041](../docs/adr/0041-openai-batch-api-for-offline-workflows.md), [0043](../docs/adr/0043-reranker-cohere-with-bge-fallback.md), [0048](../docs/adr/0048-prompt-versioning-and-lifecycle.md), [0049](../docs/adr/0049-ai-model-version-pinning.md), [0051](../docs/adr/0051-qdrant-usage-patterns.md).

Skills and integrations: [0026](../docs/adr/0026-tool-calling-scope-and-injection-defense.md), [0029](../docs/adr/0029-ai-security-posture.md), [0042](../docs/adr/0042-ocr-tesseract-baseline-cloud-fallback.md), [0052](../docs/adr/0052-ai-skills-above-tools.md), [0053](../docs/adr/0053-ai-integration-patterns.md), [0060](../docs/adr/0060-multimodal-ai-capabilities.md), [0064](../docs/adr/0064-wearables-integration.md), [0065](../docs/adr/0065-workout-programming-model.md).

Platform and infrastructure: [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0077](../docs/adr/0077-secrets-management-vault.md).

Inter-service contracts: [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### System documentation

- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — runtime topology and service map.
- [docs/DESIGN.md](../docs/DESIGN.md) — domain model, invariants, data flows.
- [docs/ROADMAP.md](../docs/ROADMAP.md) — phased delivery plan.
- [docs/quality-targets.md](../docs/quality-targets.md) — SLO / SLI / SLA catalogue.
- [docs/adr/](../docs/adr/) — full ADR index.
