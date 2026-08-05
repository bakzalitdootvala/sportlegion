# 0056. Search infrastructure for admin and user-facing catalogue (not RAG)

- **Status:** Superseded by [ADR-0092](0092-search-engine-elasticsearch-primary.md)
- **Date:** 2026-04-24
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-24 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one). 2026-04-26 — Superseded by ADR-0092: ElasticSearch promoted from deferred Phase B option to primary search backend; Postgres FTS demoted to legacy fallback. The two-class search separation (admin vs user-facing) and the boundary against RAG remain in force; only the engine choice changed.

## Context

We have **two** classes of search and they are unrelated systems:

1. **RAG retrieval** — the semantic + sparse hybrid over `documents_v1` for the AI assistant. Owned by Qdrant per [ADR-0051](0051-qdrant-usage-patterns.md). Sparse vectors (SPLADE) handle exact-match terms; dense vectors handle semantic; server-side RRF fusion. **This ADR does not touch RAG.**
2. **Application-layer search** — a non-AI query surface used by humans:
   - Admin UI ([ADR-0044](0044-admin-panel-sqladmin-mvp.md)) searching across bookings, trainers, services, locations, audit logs.
   - User-facing catalogue search ("найди мне тренировку в Берлине у тренера X").
   - Faceted filtering (price range, location, trainer gender, time-of-day availability).
   - Operator-side conversation search across handoff history.

The application-layer surface has different requirements from RAG: deterministic results, sub-100ms latency, faceted aggregations, RBAC enforcement on every result, PII access controls. Putting these queries through Qdrant would mean putting PII into the RAG corpus — a hard "no" per [ADR-0021](0021-compliance-posture.md) and [ADR-0029](0029-ai-security-posture.md). Putting RAG through the application search store would lose the dense-vector quality.

This ADR sets the doctrine for the application-layer surface. The RAG side stays untouched.

## Decision

### Phase A: Postgres-native search via `pg_trgm` + GIN + tsvector

For the launch surface, application search runs entirely on Postgres. No separate search service.

- **`pg_trgm` (trigram similarity)** for fuzzy substring search over short text (trainer names, service names, customer name+phone). GIN index on `gin_trgm_ops` per searchable column. Handles typos and partial input ("Иван" matches "Иванова, Иван-Сергей").
- **`tsvector` + `to_tsvector('english', …)` / `french` / `german` / `italian` / `hindi` / `russian`** for full-text on longer text (service descriptions, FAQ entries authored in admin). Per-locale weighted columns; GIN index. Indian tokenisation falls back to `simple` config since Postgres lacks a native Indian stemmer at our supported version — acceptable trade for the corpus size. (`russian` is kept for the diaspora.)
- **Faceted aggregation** for catalogue UI (price buckets, location, trainer gender, available windows) via materialised views refreshed on-demand or via Debezium-triggered refresh. Refresh latency target: ≤ 60 seconds after a write.
- **Filters honour RBAC at query time.** `WHERE location_id = ANY(<user's accessible locations>)` is enforced in the data-access layer, not on the client. A SQLAdmin override + a query-builder for the catalogue API.

### Postgres extensions enabled

- `pg_trgm` (built-in contrib).
- Optionally `pg_bigm` (bigram, GIN-friendly for CJK) — enable if Indian substring search proves inadequate with `pg_trgm` alone. Decision deferred to first eval pass; default off.
- `unaccent` for diacritics-insensitive search ("Cafe" matches "Café"; "Алёна" matches "Алена").

### Search API shape

A small `SearchService` in each owning service exposes typed endpoints:

```
GET /v1/admin/search/bookings?q=...&filter=...&page=...
GET /v1/admin/search/users?q=...
GET /v1/admin/search/trainers?q=...
GET /v1/admin/search/audit?q=...
GET /v1/catalogue/services?q=...&location_id=...&facets=price,duration,master_gender
```

Each endpoint:

- Validates input (Pydantic Request DTO per [ADR-0046](0046-dto-layering-and-mapping.md)).
- Applies RBAC filter from session.
- Builds a typed Postgres query (no string concatenation; SQLAlchemy Core / ORM only).
- Returns Response DTO with results + facet aggregations + pagination cursor.
- Emits OTel span; latency histogram per endpoint.

### Search across multiple entities (admin "global search")

Implemented as an explicit `UNION ALL` over per-entity queries with a unified `SearchHit` Response DTO carrying `entity_type`, `entity_id`, `display_text`, `match_score`, `match_snippets`. No cross-entity ranking sophistication — order by entity_type priority + match_score within type. Sufficient for admin "find this customer/booking/trainer fast" UX.

### Phase B: Elasticsearch (or OpenSearch) when Phase A hits limits

Move to a dedicated search service when **any** of the following hold for ≥ 30 consecutive days:

- p95 latency on any application-search endpoint > 250ms with healthy Postgres CPU < 60%. Indicates `pg_trgm` query plans are no longer adequate, not capacity.
- Faceted-aggregation refresh latency cannot stay under 60 seconds without saturating Postgres on the write path.
- Cross-entity search needs scoring / ranking sophistication beyond entity-type priority (BM25 across entity types, learning-to-rank, query understanding).
- Search corpus across catalogue + audit logs + interactions exceeds ~50 GB indexed.
- Multi-language analyzer needs (Indian stemming, Arabic if a new market lands) outpace Postgres-native tokenisers.

When triggered, the migration shape is fixed up front to keep this ADR honest:

- **Source of truth stays Postgres.** Elasticsearch / OpenSearch is a derived index, not a new system of record.
- **Replication via Debezium → RabbitMQ → ES sink connector.** Same CDC topology as the warehouse ([ADR-0035](0035-analytics-boundary-cdc.md)). One replication framework, two destinations (ClickHouse warehouse, ES search index).
- **PII handling identical to warehouse boundary.** PII columns either pseudonymised on the wire (HMAC-SHA256, [ADR-0035](0035-analytics-boundary-cdc.md)) or excluded entirely from ES indices. Searchable PII (admin-bookings-by-phone) has its own access-controlled index with separate RBAC.
- **OpenSearch over Elasticsearch** is the default if licensing / Apache-2.0 posture matters at decision time. Re-evaluate at the moment the trigger fires; ecosystem shifts.

We do not implement Phase B at design time. We implement the metrics and alerts that would tell us we need it — see Observability below.

### What is NOT in scope of this ADR

- **RAG / AI retrieval** — Qdrant per [ADR-0051](0051-qdrant-usage-patterns.md). RAG and application search will not share an index, ever. Different access patterns, different security envelopes.
- **Analytics queries** — ClickHouse warehouse per [ADR-0035](0035-analytics-boundary-cdc.md). Search ≠ analytics; ES is not a warehouse.
- **Log search** — Loki + OTel ([ADR-0018](0018-opentelemetry-collector.md)). Application search does not include "find me all logs containing trace_id X."

### Indexing discipline

Postgres GIN indexes on trigram and tsvector columns are write-amplifying. Discipline:

- Write rates on indexed tables (`bookings`, `trainers`, `services`) stay within p95 < 50ms — monitored. The migration to Phase B becomes the right answer if write latency starts paying for read sophistication.
- New searchable columns require an ADR-noted migration entry; ad-hoc `CREATE INDEX` on production-sized tables is forbidden without the [ADR-0007](0007-migration-safety-policy.md) lock-class declaration.

### Observability

- `app_search_latency_seconds{endpoint, entity_type}` — histogram, alerts on p95 > 250ms sustained.
- `app_search_results_total{endpoint, entity_type, has_results}` — counter; surfaces "0-result" rates suggesting tokeniser misconfiguration.
- `app_search_facet_refresh_lag_seconds{view_name}` — gauge; alerts on > 60s.
- `pg_index_size_bytes{table, index_name}` — gauge; tracks GIN index growth as a Phase-B-trigger leading indicator.
- `app_search_rbac_filtered_total{endpoint}` — counter of results filtered out by RBAC; non-zero is healthy, zero is suspicious (tenant misconfiguration).

## Consequences

**Easier:**
- One database for transactional + application search at launch. One backup story, one HA story, one place to grant access.
- RAG and application search remain cleanly separated — neither contaminates the other.
- The migration path to ES/OpenSearch is documented up front, with concrete trigger metrics. The Phase-A decision does not foreclose Phase B.
- Indian / French / German / Italian / English coverage (plus Russian for the diaspora) works on Postgres for the launch corpus size.

**Harder:**
- Postgres GIN indexes write-amplify on hot tables — `bookings` insert latency is the metric to watch.
- Indian full-text quality on Postgres is mediocre. If WhatsApp Business users in Mumbai start surfacing this through bad catalogue search, Phase B accelerates.
- Materialised-view refresh on writes requires a small refresh worker (or a Debezium-triggered RPC). Adding it is small work; forgetting it leaves stale facets.

## Alternatives considered

### Phase A on Elasticsearch from day one

Most "obvious" choice. Rejected because: (a) one more service to operate at launch, (b) PII handling boundary now spans two stores, (c) Postgres-native search comfortably covers our launch corpus. The Phase B migration is documented and inexpensive when it triggers.

### Use Qdrant for application search via sparse vectors

Tempting — sparse SPLADE in Qdrant gives BM25-like behaviour. Rejected because: PII enters Qdrant only over my dead body — it would conflate the RAG corpus security envelope with the booking-data envelope, and a single mis-scoped tool ([ADR-0026](0026-tool-calling-scope-and-injection-defense.md)) would leak transactional data into the LLM context window.

### Use ClickHouse for both warehouse and search

ClickHouse has full-text indexing as of recent versions. Rejected because: warehouse access patterns (large scans, aggregate-heavy) and application search access patterns (point-lookup, low-latency, RBAC-per-row) are antagonists in storage layout. Forcing them onto one engine optimises neither.

### Postgres LISTEN/NOTIFY + in-memory inverted index in the application

A clever path that keeps everything in-process. Rejected because: HA across three application instances ([ADR-0031](0031-active-active-application-deployment.md)) means three copies of the index, three rebuild times on restart, three places to debug staleness. Postgres-side index is shared and durable.

### Meilisearch / Typesense as Phase B instead of ES/OpenSearch

Lighter, simpler, often nicer DX than ES. Genuine candidates. Decision deferred to Phase B trigger time — at that point we re-evaluate against actual workload shape. The Debezium-CDC topology in this ADR remains valid regardless of the destination engine.
