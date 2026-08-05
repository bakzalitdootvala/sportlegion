# sportlegion_search

> Search and aggregation — ElasticSearch primary, per-tenant indexes, per-locale analyzers, faceted catalog and admin global search.

**Language:** English · [Русский](README.ru.md)

## 1. Purpose and bounded context

`sportlegion_search` is the **search and aggregation surface** of the platform. It serves catalog discovery for end users (sessions, classes, resources, programmes, instructors), admin global search for staff (the "type to find anything" experience), and faceted aggregations that power filter UIs. It is a **read-only projection** of state owned by other services — it does not write to source-of-truth tables.

Bounded context covers:

- **ElasticSearch as the search engine.** Per-tenant indexes with per-locale analyzers (Standard for English / fallback, French Snowball, German Snowball with `german_normalization`, Italian Snowball, Hindi analyzer with Devanagari normalisation via `indic-icu` / custom `icu_tokenizer` + `hindi_normalization` + `hindi_stemmer`, Russian Snowball for the diaspora), index templates per entity, alias-based zero-downtime reindex (per [ADR-0092](../docs/adr/0092-search-engine-elasticsearch-primary.md), which supersedes the earlier [ADR-0056](../docs/adr/0056-search-infrastructure-admin-catalogue.md) Postgres FTS plan).
- **Catalog search.** Sessions, classes, resources, programmes, instructors with faceted filters (sport, location, time window, price range, skill level, instructor).
- **Admin global search.** Cross-entity search for staff — find a booking by partial customer name, find a class by instructor, find a tenant by domain.
- **Indexer pipeline.** Consumes CDC events and domain events, projects into ElasticSearch documents, manages reindexing under alias swap.
- **Reconciliation.** Periodic reconciliation against source-of-truth services to catch drift; emits events on detected divergence.

Out of scope: write paths (every entity is owned by another service), full-text on private user data outside the catalog (handled by the owning service if at all), historical analytical aggregations (`sportlegion_warehouse`).

## 2. Public surface

### REST API

Versioned under `/api/v1/...`, contract in `docs/openapi/search.yaml`:

- `/api/v1/catalog/search` — public faceted catalog search (sessions, classes, resources, programmes).
- `/api/v1/catalog/suggest` — autocomplete / type-ahead.
- `/api/v1/catalog/aggregations` — counts and facet buckets for filter UIs.
- `/api/v1/admin/search` — staff cross-entity search (requires staff JWT).
- `/api/v1/admin/reindex/{entity}` — operator-triggered reindex (requires platform-admin JWT).

End-user endpoints accept either a user JWT (for personalised ranking and tenant scoping) or a public anonymous request (for public catalog browsing within a tenant).

### Events published

Published to topic exchange `sportlegion.search.events`:

- `search.index_lag_detected.v1` — indexer lag breached threshold.
- `search.reconciliation_drift_detected.v1` — periodic reconciliation found divergence between source and index.
- `search.reindex_completed.v1` — alias swap finished after a reindex job.

### Events consumed

Subscribes to CDC topics (per [ADR-0035](../docs/adr/0035-analytics-boundary-cdc.md)) and domain events:

- From `sportlegion.booking.events`: `session.scheduled.v1`, `session.cancelled.v1`, `session.rescheduled.v1`, `class.scheduled.v1`, `class.cancelled.v1`, `class.capacity_changed.v1`, `tenant.provisioned.v1`, `tenant.suspended.v1`, `user.profile_updated.v1` (for instructor profiles).
- From CDC topics for entity tables: row-level changes to projection-relevant tables.

The indexer pipeline applies idempotent upserts keyed by `(tenant_id, entity_type, entity_id)`.

### Real-time channels

None. Search is a pull API; live availability is owned by `sportlegion_realtime`.

## 3. Dependencies

### Internal dependencies

- **ElasticSearch cluster** — primary store; per-tenant indexes with rollover and ILM (per [ADR-0092](../docs/adr/0092-search-engine-elasticsearch-primary.md)).
- **Redis (host-local)** — query result cache, suggester payload cache.
- **RabbitMQ** — publishes search events, consumes CDC and domain events.
- **HashiCorp Vault** — ElasticSearch credentials and TLS material (per [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — synchronous HTTP for fact validation during reconciliation; not on the hot search path.

### External dependencies

None directly. ElasticSearch is self-hosted on the same three peer-class hosts.

## 4. Configuration

### Environment variables

Prefix `SPORTLEGION_SEARCH_`, see [sportlegion_search/config.py](config.py) for the typed schema. Required:

- `ELASTICSEARCH_URLS` — comma-separated cluster node URLs.
- `ELASTICSEARCH_USERNAME_REF`, `ELASTICSEARCH_PASSWORD_REF` — Vault references.
- `ELASTICSEARCH_CA_CERT_PATH` — CA cert for TLS to the cluster.
- `REDIS_LOCAL_URL` — query cache.
- `RABBITMQ_URL` — AMQP DSN.
- `BOOKING_SERVICE_URL` — internal HTTP target for reconciliation.

### Vault paths

- `secret/sportlegion/search/elasticsearch/credentials` — service account for the ES cluster.
- `secret/sportlegion/search/elasticsearch/tls` — CA / client certs.
- No dynamic Postgres credentials — the search service does not own a Postgres database.

### Feature flags

Read from the central feature-flag store (per [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Search-relevant flags include `personalised_ranking_enabled`, `indic_analyzer_enabled` (Hindi normalisation pipeline for IN tenants), `cross_cluster_search_enabled` (deferred per ROADMAP Phase 17.5), `query_cache_enabled`.

## 5. Local development

### Prerequisites

- Python 3.12 with the project's `uv` virtualenv.
- Docker Compose stack: `elasticsearch` (single-node mode for dev), `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- Sufficient host RAM for ES single-node (≥4 GB allocated).

### Running the service

```bash
docker compose up -d elasticsearch redis rabbitmq vault-dev otel-collector
make search-bootstrap-templates
make search-reindex
make run svc=search
```

The service binds to `127.0.0.1:8006`. `make search-bootstrap-templates` installs index templates and component templates; `make search-reindex` populates indexes from a fresh fetch against the source-of-truth services.

### Running tests

```bash
make test svc=search
make test svc=search type=e2e
```

End-to-end tests run against a real (single-node) ElasticSearch container — no mocking of the search engine.

### Migrations

There are **no SQL migrations** for this service. Schema lives in ElasticSearch index templates, managed by code under `sportlegion_search/index_templates/`. Template upgrades follow alias-swap reindex via `make search-reindex` and `make search-reconcile`.

## 6. SLOs and SLAs

`sportlegion_search` is a **Tier 2** service (degraded search falls back to a smaller candidate set from cache; degraded admin global search is staff-impacting but not customer-impacting). Targets per [docs/quality-targets.md](../docs/quality-targets.md):

- Availability: **99.9%**.
- Catalog search latency p95: **≤120 ms**.
- Suggest / autocomplete latency p95: **≤80 ms**.
- Indexer lag p95 (event → index visible): **≤2 s**.
- Reconciliation drift: **≤0.05%** rolling 24-hour window; `search.reconciliation_drift_detected.v1` paged when breached.
- RTO: **≤2 minutes**.
- RPO: not applicable as a primary store; rebuildable from source within bounded recovery window.

## 7. Cross-references

### Related ADRs

Search and indexing: [0035](../docs/adr/0035-analytics-boundary-cdc.md), [0044](../docs/adr/0044-admin-panel-sqladmin-mvp.md), [0056](../docs/adr/0056-search-infrastructure-admin-catalogue.md) (superseded by [0092](../docs/adr/0092-search-engine-elasticsearch-primary.md)), [0092](../docs/adr/0092-search-engine-elasticsearch-primary.md).

I18n and locale: [0013](../docs/adr/0013-i18n-via-jsonb.md).

Platform and infrastructure: [0031](../docs/adr/0031-active-active-application-deployment.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0086](../docs/adr/0086-capacity-planning-baseline.md), [0089](../docs/adr/0089-wireguard-mesh-network.md).

Inter-service contracts: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### System documentation

- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — runtime topology and service map.
- [docs/DESIGN.md](../docs/DESIGN.md) — domain model, invariants, data flows.
- [docs/ROADMAP.md](../docs/ROADMAP.md) — phased delivery plan (Phase 17 = ES primary, Phase 17.5 = deferred CCR/CCS).
- [docs/quality-targets.md](../docs/quality-targets.md) — SLO / SLI / SLA catalogue.
- [docs/adr/](../docs/adr/) — full ADR index.
