# 0051. Qdrant usage patterns: filterable HNSW, ACORN, multi-vector, Matryoshka truncation, Query API

- **Status:** Proposed
- **Date:** 2026-04-23
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-23 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0016](0016-rag-as-langgraph-stategraph.md) picked Qdrant as the vector store but stopped at "we use Qdrant." Qdrant in 2025–2026 (versions 1.14 through 1.16) has grown well past a plain HNSW implementation — filterable HNSW, the ACORN algorithm for selective filters, multi-vector storage, the unified Query API, and server-side fusion of dense+sparse retrieval. At the same time, OpenAI's `text-embedding-3-large` is trained with Matryoshka Representation Learning (MRL), which means we can use the same stored vector at multiple dimensions for different query tiers.

We need a doctrine: which features we use, which we defer, how collections are structured, and how query cost is kept under control. Without this ADR the first implementation would land an accidental shape that's hard to migrate out of.

## Decision

### Embedding model and dimension strategy

- **Primary embedding model:** `text-embedding-3-large` (3072 native dimensions, MRL-trained). Pinned per [ADR-0049](0049-ai-model-version-pinning.md).
- **Storage:** vectors are stored at full 3072 dimensions in Qdrant. Storage is cheap; re-embedding the corpus to change storage dimensions is expensive.
- **Query tiers via MRL truncation:** at query time, we truncate the query vector (and mirror the configured `vector_config`) to one of three dimension tiers:

| Tier | Dimensions | Use case | When |
| --- | --- | --- | --- |
| **A (cheap)** | 256 | Classifier-driven quick scans, cold-cache warm-up, analytics sweeps | `intent_router` fast filter, "did we already answer this?" dedupe lookups |
| **B (default)** | 1024 | Default RAG retrieval for user queries | All `Retrieval Agent` calls unless flagged otherwise |
| **C (precision)** | 3072 (full) | Grounding re-pass after a Self-RAG critique; precision-critical intents | `grounding_check` second-pass; intents classified as `precision_required=true` |

- MRL property: for an MRL-trained model, truncating the first N dimensions of the embedding and L2-renormalising preserves ranking quality to a known degree — 256 dims typically hits 95%+ of the 3072-dim recall on well-matched corpora. Eval gate ([ADR-0040](0040-fine-tuning-strategy.md)) validates this empirically per tier; if Tier A recall drops below 0.85 of Tier C on our labelled set, Tier A is disabled until corpus or threshold is revisited.
- **Client-side truncation:** OpenAI supports the `dimensions` parameter on the embedding call, which returns a pre-truncated, renormalised vector. We use that parameter directly; no manual slicing.
- **Storage footprint impact:** bytes per vector at fp32 are 4 × dims. Storing at 3072 fp32 = 12 KB/vector; a 100k-doc corpus = ~1.2 GB. Manageable. When corpus exceeds ~1M docs, we revisit scalar fp16 (halves storage) or binary quantization (see below).

### Collection layout

- **`documents_v1`** — primary RAG corpus: services, trainers, locations, policies, FAQs. Central collection, most writes, most reads.
- **`few_shot_examples_v1`** — per [ADR-0027](0027-few-shot-examples-as-versioned-files.md), few-shot examples are versioned markdown under `sportlegion_ai/few_shots/`. Their dense vectors live in this Qdrant collection for similarity-based retrieval. Point ID = a deterministic UUIDv5 over `(intent, locale, rank)`, so re-embedding the same pack reproduces the same IDs rather than orphaning points.
- **`historical_interactions_v1`** — (deferred, Phase 5) anonymised past Q&A for analogical retrieval.

Collection names are version-suffixed. Reindex = new collection (`documents_v2`), dual-write, atomic read cutover, drop `_v1`. Never mutate a live collection's schema. This is [ADR-0007](0007-migration-safety-policy.md) discipline applied to vector stores.

### Vector configuration per point (multi-vector)

Each point in `documents_v1` stores multiple named vectors:

```python
vectors_config = {
    "dense": VectorParams(
        size=3072,
        distance=Distance.COSINE,
        multivec_config=None,  # single dense vector per point
    ),
    "dense_title": VectorParams(
        size=1024,  # smaller model or truncated; title-only
        distance=Distance.COSINE,
    ),
    "sparse": SparseVectorParams(
        index=SparseIndexParams(on_disk=False),
    ),
}
```

- **`dense`** — full document body embedding (`text-embedding-3-large` at 3072 dim, MRL-enabled, truncated at query time per tier).
- **`dense_title`** — embedding of the document's title/name only; used for head-weighted retrieval where the entity name is the most discriminative signal (service names, trainer handles).
- **`sparse`** — SPLADE-style sparse vector for exact-match keywords (gym names, specific procedure names, numeric identifiers the dense model fuzzes through).

Fusion across these at query time uses the Query API (below).

### Payload schema and indexed fields

```python
payload = {
    "doc_id": "<uuidv7>",
    "entity_type": "service" | "trainer" | "location" | "faq" | "policy" | "procedure",
    "location_id": "<uuid>" | None,
    "locale": "en" | "fr" | "de" | "it" | "hi" | "ru",
    "active": True | False,
    "updated_at": "<iso8601>",
    "source": "cms" | "import" | "manual" | "ai_drafted",
    "chunk_index": int,  # for chunked documents
    "tags": [str],
}
```

Indexed payload fields (for filterable HNSW): `entity_type`, `location_id`, `locale`, `active`, `source`. `updated_at` is not indexed (range filters are rare); `tags` is not indexed (kept as stored payload only until we see a query pattern that benefits).

### Filterable HNSW + ACORN

- **Filterable HNSW** (Qdrant native): indexed payload fields extend the HNSW graph with edges respecting those values. Filters applied **during** graph traversal, not post-filter. Our most common filter — `location_id` + `locale` — gets near-unfiltered latency.
- **ACORN** (Qdrant 1.16+): when filter selectivity is high (e.g., a rarely-used locale at a small gym → <5% of corpus matches), standard filterable HNSW can lose recall because most neighbours are filtered out. ACORN walks the graph further (neighbours-of-neighbours) to recover. Qdrant auto-selects ACORN when estimated selectivity falls below 0.1. We accept the default behaviour and monitor recall via the eval gate.
- Configuration: `hnsw_config = {"m": 32, "ef_construct": 256}`. At query time, `search_params = {"hnsw_ef": 128, "exact": false}`. These are starting defaults; tuned after benchmark against the labelled eval set on realistic corpus size.

### Query API: the canonical retrieval pattern

All reads from `documents_v1` go through `query_points` (Query API), not the legacy `search`. Example:

```python
response = client.query_points(
    collection_name="documents_v1",
    prefetch=[
        Prefetch(
            query=query_dense_1024,      # truncated to Tier B
            using="dense",
            limit=30,
            filter=Filter(must=[
                FieldCondition(key="location_id", match=MatchValue(value=user_location)),
                FieldCondition(key="active", match=MatchValue(value=True)),
            ]),
        ),
        Prefetch(
            query=query_sparse,
            using="sparse",
            limit=30,
            filter=<same filter>,
        ),
    ],
    query=FusionQuery(fusion=Fusion.RRF),   # Reciprocal Rank Fusion
    limit=20,
    with_payload=True,
)
```

- **Primary fusion strategy: RRF** — dense and sparse results combined by reciprocal-rank fusion server-side. No client-side re-ranking for the fusion step.
- **Top-K after fusion = 20**, fed into the external reranker ([ADR-0043](0043-reranker-cohere-with-bge-fallback.md)) which cuts to top-N = 5 for synthesis.
- **Multi-stage retrieval** (Tier-B → Tier-C rescore): when a query is flagged `precision_required`, we run a first Query API pass at Tier B (1024 dim), take top-40, then rescore those 40 using Tier C (3072 dim) vectors already on-server. Saves the cost of full-precision Query API on the entire corpus.

### Quantization posture

- **Today: fp32.** Storage is not the bottleneck at our corpus size.
- **When corpus > 500k points:** enable scalar fp16 quantization. Halves storage, negligible recall loss on Qdrant's reference benchmarks.
- **When corpus > 1M points:** evaluate binary quantization. Qdrant's BQ with rescoring preserves ~95% recall at 32× compression. Decision to enable is an ADR amendment, not an implicit change.
- **Not used:** product quantization — gives up recall for memory savings we don't yet need.

Important: quantization and MRL truncation are **orthogonal**. We can run both (e.g., Tier B query + fp16 storage). MRL reduces dimensions on query; quantization reduces bytes per dimension on storage.

### What we explicitly do NOT use (yet)

- **GPU-accelerated HNSW indexing** (Qdrant 2026 feature): bulk ingestion is not a hot path for us; we re-index during off-hours as a batch job. Revisit when corpus > 10M.
- **Recommendation API** (`recommend_points` with positive/negative examples): tempting for "similar services" UX, deferred to Phase 6 when we have interaction data to seed it.
- **GraphRAG / knowledge-graph retrieval**: Qdrant is not a property graph. If we ever need entity-and-relation retrieval (Microsoft GraphRAG style), that's a new datastore (Neo4j or similar) and a new ADR. Our corpus doesn't justify it.
- **Discover API** (triplet-based exploration): same story as Recommendation API, interesting but not on the critical path.

### HA and operational posture

- **Two Qdrant replicas** in the primary-host region ([ADR-0019](0019-postgres-ha-patroni-etcd.md) co-location pattern): primary + warm standby, Qdrant native replication.
- **No per-host Qdrant in the active-active topology.** The source of truth for embeddable content is outside Qdrant — documents in Postgres, few-shot packs in the repository per [ADR-0027](0027-few-shot-examples-as-versioned-files.md); in the worst-case full Qdrant loss, we re-embed from those. RTO is measured in hours for a full 100k-doc re-embed with OpenAI Batch API ([ADR-0041](0041-openai-batch-api-for-offline-workflows.md)) — acceptable for an auxiliary retrieval system per [ADR-0006](0006-fail-open-for-auxiliary-systems.md).
- **Backup:** nightly Qdrant snapshot to MinIO `backups/` ([ADR-0045](0045-object-storage-minio.md)). Retention 14 days.
- **Upgrade policy:** Qdrant minor versions on the Postgres cadence ([ADR-0037](0037-dependency-security-and-sbom.md)). Major versions require a compatibility re-eval.

### Observability

- `qdrant_query_latency_seconds{collection, tier, fused}` — histogram. Tier label A/B/C.
- `qdrant_query_points_prefetched_total{collection, using}` — counter by vector name.
- `qdrant_filter_selectivity_observed` — distribution; catches pathological filters (selectivity < 0.01 means the filter is too narrow and we should be using a different lookup entirely).
- `qdrant_collection_points_total{collection}` — gauge. Feed into corpus-size-based decisions (fp16 / BQ enablement).
- `qdrant_recall_estimate_weekly` — populated by the weekly eval-set run against the production collection; alerts on regression > 3pp.

### Migration rule

Changes to `vectors_config` (adding a named vector, changing dims, changing distance metric) or `hnsw_config` require a new collection and a dual-write migration ([ADR-0007](0007-migration-safety-policy.md)). Changes to payload indexing are additive-safe: adding an indexed field is a rolling operation Qdrant handles in place. Removing an indexed field also safe. Changing a payload field's *type* is not — same treatment as a column type change.

## Consequences

**Easier:**
- 4–8× cost and latency reduction on Tier A queries without giving up quality on the queries that matter.
- Hybrid dense+sparse retrieval unified server-side via Query API — no client-side fusion code to maintain.
- Filter-heavy queries (our baseline: every query carries `location_id` + `locale`) run at near-unfiltered speed thanks to filterable HNSW.
- Clear upgrade path: fp16 at 500k points, BQ at 1M points, GPU indexing at 10M.

**Harder:**
- Three query tiers add branching in the retrieval code; routing logic ("which tier does this call use?") lives in a helper that needs eval coverage.
- Multi-vector configuration means the corpus writer must produce three vectors per point at ingestion time — extra pipeline complexity and extra embedding cost. Mitigated by embedding only the dense vector eagerly and computing `dense_title` + `sparse` lazily in a batch job ([ADR-0041](0041-openai-batch-api-for-offline-workflows.md)).
- Tier-A recall is a moving target on our corpus; needs periodic re-evaluation. Handled by the weekly recall eval.

## Alternatives considered

### Single tier at 3072 dim, no MRL truncation

Simplest code path. Wastes the MRL property we're paying for. Tier A queries (router-driven quick lookups) pay full embedding + retrieval cost on every call. **Rejected.**

### Single tier at 1024 dim

Fixes the cost on Tier A but caps the ceiling on high-precision queries. Precision-critical intents (safety-sensitive procedure explanations) suffer measurable recall drop. **Rejected.**

### `text-embedding-3-small` at 1536 dim instead of `-large` at 3072

Smaller model, less compute, less storage. We're paying for the quality headroom at Tier C; moving to `-small` pushes Tier C back to where Tier B sits today. Worth a re-eval at the 6-month mark. **Deferred**, not rejected outright.

### pgvector instead of Qdrant

Already decided against in [ADR-0016](0016-rag-as-langgraph-stategraph.md) on recall/latency grounds. Revisiting here for completeness: pgvector in Postgres 17 is much better than two years ago but still lacks native sparse vectors, filterable-HNSW + ACORN equivalents, and multi-vector configuration. **Rejected.**

### Weaviate / Milvus / Pinecone

- **Weaviate:** richer schema modelling, comparable filtering; Qdrant wins on filterable-HNSW maturity and Rust footprint.
- **Milvus:** larger-scale focus; operational overhead too high for our corpus size.
- **Pinecone:** SaaS-only, contradicts self-hosted posture established in [ADR-0022](0022-langchain-langgraph-role-split.md) and [ADR-0045](0045-object-storage-minio.md).

**Rejected.** Qdrant stays.

### BM25 only (no dense retrieval)

Cheaper, deterministic, explainable. Loses on semantic matches — the whole point of RAG. **Rejected.**

### Dense only (no sparse fusion)

Simpler. Loses on exact-match queries (brand names, specific product SKUs). Sparse vectors are cheap to maintain. **Rejected** in favour of hybrid.
