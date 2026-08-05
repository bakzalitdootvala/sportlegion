# sportlegion_ai

> RAG-ассистент — three-agent LangGraph pipeline, multi-provider LLM router, Qdrant vector store, wearables-aware reasoning.

**Язык:** [English](README.md) · Русский

## 1. Назначение и bounded context

`sportlegion_ai` — **conversational и recommendation мозг** платформы. Владеет LangGraph state-graph пайплайном, который питает user-facing chat (через `sportlegion_bot`), recommendation engine для сессий и программ, слой интерпретации wearable-данных, а также offline batch workloads, которые готовят embeddings и few-shot examples.

Bounded context покрывает:

- **RAG pipeline.** Three-agent role decomposition (retriever → reasoner → critic), реализованная как LangGraph `StateGraph` (по [ADR-0016](../docs/adr/0016-rag-as-langgraph-stategraph.md), [ADR-0022](../docs/adr/0022-langchain-langgraph-role-split.md), [ADR-0028](../docs/adr/0028-multi-agent-role-decomposition.md)).
- **Multi-provider LLM router.** Anthropic / OpenAI / региональные провайдеры маршрутизируются по capability, latency, cost и per-tenant policy (по [ADR-0024](../docs/adr/0024-multi-provider-chat-model-router.md), [ADR-0049](../docs/adr/0049-ai-model-version-pinning.md)).
- **Vector retrieval.** Qdrant для embedding-поиска, per-tenant collections, hybrid retrieval с BM25 fallback (по [ADR-0051](../docs/adr/0051-qdrant-usage-patterns.md)).
- **Reranking.** Cohere Rerank как primary, BGE-Reranker self-hosted как fallback (по [ADR-0043](../docs/adr/0043-reranker-cohere-with-bge-fallback.md)).
- **Tool calling и skills.** Бронирования, расписания, wearable summaries — экспонированы как skills (по [ADR-0026](../docs/adr/0026-tool-calling-scope-and-injection-defense.md), [ADR-0052](../docs/adr/0052-ai-skills-above-tools.md)).
- **Wearables ingestion.** Strava, Garmin, WHOOP, Polar через OAuth; данные активности и восстановления подаются в reasoning-контекст (по [ADR-0064](../docs/adr/0064-wearables-integration.md)).
- **Workout programming.** Структурированные sets / reps / RPE / tempo программы, написанные тренерами, исполняемые против истории пользователя (по [ADR-0065](../docs/adr/0065-workout-programming-model.md)).
- **Multimodal.** Image и document inputs (медицинские справки, training plans) — обрабатываются через OCR baseline и cloud-vision fallback (по [ADR-0042](../docs/adr/0042-ocr-tesseract-baseline-cloud-fallback.md), [ADR-0060](../docs/adr/0060-multimodal-ai-capabilities.md)).
- **Prompt lifecycle.** Версионированные промпты с promotion gates, structured outputs по умолчанию (по [ADR-0023](../docs/adr/0023-prompt-construction-order-and-caching.md), [ADR-0025](../docs/adr/0025-structured-output-default.md), [ADR-0048](../docs/adr/0048-prompt-versioning-and-lifecycle.md)).
- **Offline workloads.** OpenAI Batch API для non-interactive jobs (по [ADR-0041](../docs/adr/0041-openai-batch-api-for-offline-workflows.md)); fine-tuning стратегия по [ADR-0040](../docs/adr/0040-fine-tuning-strategy.md).

Out of scope: messenger transport (`sportlegion_bot`), booking transactions (`sportlegion_booking`), notification delivery (`sportlegion_notifications`).

## 2. Public surface

### REST API

Версионирован под `/api/v1/...`, контракт в `docs/openapi/ai.yaml`:

- `/api/v1/conversations/...` — старт, продолжение, summary разговора; streaming responses через SSE.
- `/api/v1/recommendations/...` — pull-mode рекомендации сессий, классов, программ.
- `/api/v1/embeddings/...` — генерация embeddings для downstream-использования (admin / internal).
- `/api/v1/wearables/...` — OAuth callback, manual sync trigger, summary endpoints.
- `/api/v1/skills/...` — skill registry introspection (какие skills доступны какому tenant).

Все endpoints требуют service JWT (по [ADR-0080](../docs/adr/0080-service-to-service-auth.md)) — AI-сервис не экспонируется конечным пользователям напрямую; `sportlegion_bot` и будущий web frontend — единственные callers.

### Публикуемые события

Публикуются в topic exchange `sportlegion.ai.events`:

- `ai.recommendation_generated.v1` — pre-computed рекомендация готова к доставке.
- `ai.recommendation_accepted.v1` — пользователь принял, может триггерить auto-booking в `sportlegion_booking`.
- `ai.conversation_summarised.v1` — long-conversation summary для `sportlegion_warehouse`.
- `ai.wearable_anomaly_detected.v1` — recovery / overtraining сигнал, о котором стоит уведомить пользователя.
- `ai.skill_invoked.v1` — audit event для tool-calling активности.

### Потребляемые события

- Из `sportlegion.bot.events`: `bot.message_received.v1` — entry point conversational pipeline (бот делегирует reasoning AI-сервису).
- Из `sportlegion.booking.events`: `booking.completed.v1` — питает training history пользователя.
- Из `sportlegion.warehouse.events`: `warehouse.feature_view_updated.v1` — триггерит обновление recommendation cache.

### Real-time каналы

Server-Sent Events под `/api/v1/conversations/{id}/stream` для стриминга token output к caller'у (типично long-running request handler в `sportlegion_bot`). WebSocket нет — AI-сервис request/response со streaming responses.

## 3. Зависимости

### Внутренние зависимости

- **Реляционного стора нет.** Сервис не владеет базой, по [ADR-0072](../docs/adr/0072-database-per-service.md). Промпты и few-shot паки — версионируемые файлы в этом репозитории ([ADR-0048](../docs/adr/0048-prompt-versioning-and-lifecycle.md), [ADR-0027](../docs/adr/0027-few-shot-examples-as-versioned-files.md)); состояние диалога живёт в Redis; всё, чему нужны долговечные строки, принадлежит владеющему сервису и берётся через его API.
- **Qdrant** — vector store для RAG corpus, per-tenant collections (по [ADR-0051](../docs/adr/0051-qdrant-usage-patterns.md)).
- **Redis (host-local)** — RAG-shared cache (retrieval results, prompt cache hits), per-conversation working memory.
- **RabbitMQ** — публикует AI-события, потребляет bot/booking/warehouse-события.
- **Object storage (MinIO/S3)** — загруженные документы, OCR artifacts, prompt corpus snapshots.
- **HashiCorp Vault** — LLM API keys, OAuth client secrets, wearable provider credentials (по [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — синхронный HTTP для catalog reads, профиля пользователя, истории.

### Внешние зависимости

- **Anthropic API** (`api.anthropic.com`) — primary LLM провайдер.
- **OpenAI API** (`api.openai.com`) — secondary LLM провайдер, embeddings, OpenAI Batch API для offline workloads.
- **Cohere API** — Rerank как primary reranker.
- **Strava / Garmin / WHOOP / Polar** OAuth APIs для wearable ingestion.
- **Tesseract** (self-hosted) для OCR baseline; cloud vision (Anthropic / OpenAI vision) для fallback.

## 4. Конфигурация

### Переменные окружения

Префикс `SPORTLEGION_AI_`, см. [sportlegion_ai/config.py](config.py) для типизированной схемы. Обязательные:

- `REDIS_LOCAL_URL` — RAG cache.
- `RABBITMQ_URL` — AMQP DSN.
- `QDRANT_URL` — vector store.
- `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_ACCESS_KEY_REF`, `OBJECT_STORAGE_SECRET_KEY_REF` — RAG-корпус и batch I/O.
- `BOOKING_API_BASE_URL` — вышестоящие чтения каталога.
- `COHERE_API_KEY_REF`, `BGE_RERANKER_FALLBACK_URL` — реранкинг (по [ADR-0043](../docs/adr/0043-reranker-cohere-with-bge-fallback.md)).

`DATABASE_URL` нет — см. *Внутренние зависимости* выше. Все настройки, обязательные и опциональные, перечислены в [`.env.example`](../.env.example).

### Vault paths

- `secret/sportlegion/ai/llm/anthropic`, `secret/sportlegion/ai/llm/openai` — ключи LLM-провайдеров.
- `secret/sportlegion/ai/reranker/cohere` — Cohere Rerank key.
- `secret/sportlegion/ai/wearables/strava`, `.../garmin`, `.../whoop`, `.../polar` — OAuth client secrets per provider.
- `secret/sportlegion/ai/qdrant` — Qdrant API key.

Роли `database/creds/` нет: у AI-сервиса нет базы, значит Vault нечему выдавать учётки.

### Feature flags

Читаются из центрального feature-flag store (по [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Релевантные AI-флаги: `multi_agent_debate_enabled`, `self_rag_critic_loop_enabled`, `human_in_the_loop_required`, `wearables_strava_enabled`, `multimodal_ocr_enabled`, `cohere_rerank_primary`, `bge_rerank_fallback`.

## 5. Локальная разработка

### Prerequisites

- Python 3.12 с проектным `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `qdrant`, `minio`, `vault-dev`, `otel-collector`.
- Dev `.env`, заполненный хотя бы одним LLM-провайдер API ключом (Anthropic рекомендуется).
- Для тестов wearables: provider sandbox accounts (Strava developer app и т.д.).

### Запуск сервиса

```bash
docker compose up -d redis rabbitmq qdrant minio vault-dev otel-collector
make ai-corpus-bootstrap
make run svc=ai
```

Сервис биндится на `127.0.0.1:8003`. Первый запуск требует `make ai-corpus-bootstrap` для заполнения Qdrant collection из seed corpus; дальше CDC/event-driven updates держат его свежим.

### Запуск тестов

```bash
make test svc=ai
make test svc=ai type=e2e
```

End-to-end тесты используют записанные LLM-ответы (VCR-style) для детерминированности; `make test svc=ai type=live-llm` гоняет против реальных провайдеров и запускается только nightly.

### Миграции

Их нет. У AI-сервиса нет схемы. Его долговечные артефакты — файлы под контролем версий (промпты, few-shot паки) и коллекции Qdrant, которые эволюционируют последовательностью «создать новую / dual-write / переключить / удалить» из [ADR-0051](../docs/adr/0051-qdrant-usage-patterns.md), а не через Alembic.

## 6. SLO и SLA

`sportlegion_ai` — **Tier 2** сервис (его деградация откатывает `sportlegion_bot` в non-AI conversational responses). Targets по [docs/quality-targets.ru.md](../docs/quality-targets.ru.md):

- Availability: **99.9%**.
- Latency: **first-token p95 ≤2.5 с**, **full-response p95 ≤8 с** для типичного conversational turn (latency LLM-провайдера доминирует).
- Recommendation generation latency p95: **≤500 ms** (cached; cold path ≤4 с).
- RTO: **≤2 минуты**.
- RPO: **≤5 минут** для prompt registry; conversation working memory в Redis — best-effort.

## 7. Cross-references

### Связанные ADR

RAG и оркестрация: [0016](../docs/adr/0016-rag-as-langgraph-stategraph.md), [0022](../docs/adr/0022-langchain-langgraph-role-split.md), [0028](../docs/adr/0028-multi-agent-role-decomposition.md), [0050](../docs/adr/0050-self-rag-critic-loop.md), [0054](../docs/adr/0054-multi-agent-debate.md), [0055](../docs/adr/0055-no-crewai-no-autogen.md), [0069](../docs/adr/0069-human-in-the-loop-interrupt-pattern.md).

LLM и retrieval: [0023](../docs/adr/0023-prompt-construction-order-and-caching.md), [0024](../docs/adr/0024-multi-provider-chat-model-router.md), [0025](../docs/adr/0025-structured-output-default.md), [0027](../docs/adr/0027-few-shot-examples-as-versioned-files.md), [0040](../docs/adr/0040-fine-tuning-strategy.md), [0041](../docs/adr/0041-openai-batch-api-for-offline-workflows.md), [0043](../docs/adr/0043-reranker-cohere-with-bge-fallback.md), [0048](../docs/adr/0048-prompt-versioning-and-lifecycle.md), [0049](../docs/adr/0049-ai-model-version-pinning.md), [0051](../docs/adr/0051-qdrant-usage-patterns.md).

Skills и интеграции: [0026](../docs/adr/0026-tool-calling-scope-and-injection-defense.md), [0029](../docs/adr/0029-ai-security-posture.md), [0042](../docs/adr/0042-ocr-tesseract-baseline-cloud-fallback.md), [0052](../docs/adr/0052-ai-skills-above-tools.md), [0053](../docs/adr/0053-ai-integration-patterns.md), [0060](../docs/adr/0060-multimodal-ai-capabilities.md), [0064](../docs/adr/0064-wearables-integration.md), [0065](../docs/adr/0065-workout-programming-model.md).

Платформа и инфраструктура: [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0077](../docs/adr/0077-secrets-management-vault.md).

Межсервисные контракты: [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### Системная документация

- [docs/ARCHITECTURE.ru.md](../docs/ARCHITECTURE.ru.md) — runtime-топология и карта сервисов.
- [docs/DESIGN.ru.md](../docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [docs/ROADMAP.ru.md](../docs/ROADMAP.ru.md) — фазированный план поставки.
- [docs/quality-targets.ru.md](../docs/quality-targets.ru.md) — каталог SLO / SLI / SLA.
- [docs/adr/](../docs/adr/) — полный индекс ADR.
