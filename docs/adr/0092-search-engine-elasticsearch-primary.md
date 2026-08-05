# 0092. Search engine — ElasticSearch as primary; supersedes ADR-0056

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one). **Supersedes [ADR-0056](0056-search-infrastructure-admin-catalogue.md)** which targeted Postgres FTS as the primary engine.

## Context

[ADR-0056](0056-search-infrastructure-admin-catalogue.md) chose Postgres FTS (`pg_trgm` + `tsvector`) as the primary search backend, with ElasticSearch as a deferred Phase B option triggered by sustained p95 latency or corpus growth. The reasoning was operational simplicity — one fewer infrastructure component to maintain, all search load handled by the existing Postgres cluster.

That trade-off is being **revised**. Several factors compound:

1. **Service decomposition** ([ADR-0071](0071-service-decomposition-nine-services.md)) carved out `sportlegion_search` as its own service with its own database. The "fewer components" argument loses force when search is already its own dedicated service — adding a dedicated search engine to it is incremental, not foundational.

2. **Multi-tenancy** ([ADR-0073](0073-multi-tenancy-organization.md)) creates a strong case for **per-tenant search indexes**. ElasticSearch's index-per-tenant pattern is mature and operationally proven; Postgres FTS would force `WHERE tenant_id = ?` filtering on every query, which is correct but defeats some of the optimisations a dedicated search engine offers.

3. **Search feature ambition.** The catalog supports complex faceted queries (sport family + skill level + location + price range + free-text), Indian / French / German / Italian / Russian tokenisation, fuzzy match, "did you mean" suggestions, autocomplete, learning-to-rank for personalised result ordering. Postgres FTS handles the basic cases adequately but struggles with the advanced ones — relevance tuning is harder, custom analyzers are limited, multi-locale handling requires per-locale tsvectors.

4. **Ecosystem depth.** ElasticSearch is the **industry-standard search engine** for SaaS platforms: per-locale analyzers ship in-tree, learning-to-rank exists as a maintained plugin, index-lifecycle and relevance-tuning tooling is off-the-shelf, and client libraries are first-party. Postgres FTS carries none of that surface — every one of those capabilities would be hand-built here.

5. **Operational confidence.** ElasticSearch (or its OpenSearch fork) is run at scale by tens of thousands of teams; runbooks, scaling patterns, troubleshooting tools are abundant.

The cost — running an ElasticSearch cluster — is acceptable: at three peer-class hosts per [ADR-0086](0086-capacity-planning-baseline.md), each can run an ElasticSearch node (3-node cluster, quorum-based, fitted for HA).

## Decision

**ElasticSearch is the primary search backend.** A 3-node ElasticSearch cluster runs across the three peer-class hosts. Postgres FTS is **demoted** from primary to legacy reference — used only by ad-hoc operator scripts and as a fallback for emergencies, not by the search service in normal operation.

**The decision in [ADR-0056](0056-search-infrastructure-admin-catalogue.md) is superseded.** That ADR is updated to status "Superseded by ADR-0092" while retaining its content as historical record.

### Cluster topology

- **3 ElasticSearch nodes**, one per host (Host A in EU, Host B in Americas, Host C in APAC)
- All three nodes are **master-eligible** + **data nodes** + **ingest nodes** (i.e. unified roles for MVP scale; node specialisation is an option at scale)
- **Quorum-based master election** — discovery via `discovery.seed_hosts` listing the three WireGuard internal addresses (`10.0.0.1`, `10.0.0.2`, `10.0.0.3` per [ADR-0089](0089-wireguard-mesh-network.md))
- **Cross-region replication** for indexes that need global queryability — initially via Cross-Cluster Replication (CCR) is **deferred**; for MVP, all indexes live on all three nodes via standard primary+replica shard distribution

### Per-tenant index strategy

Each tenant gets **one ElasticSearch index per searchable entity per tenant**:

```
sportlegion-{entity}-{tenant_id}
```

Examples:
- `sportlegion-services-abc123def456`
- `sportlegion-trainers-abc123def456`
- `sportlegion-locations-abc123def456`
- `sportlegion-bookings-admin-abc123def456` (admin-only search over bookings)
- `sportlegion-users-admin-abc123def456` (admin-only search over users — strict ACL)

**Per-tenant indexes** rather than one shared index with `tenant_id` filter, because:

- **Hard isolation**: a misconfigured query cannot return another tenant's data even by accident — the tenant's index name is in the URL
- **Tenant-specific analyzers / tokenisers**: an Indian-only tenant uses the Hindi analyzer; a French tenant uses the French Snowball analyzer; a German tenant uses German Snowball; an Italian tenant uses Italian Snowball; configurable per index
- **Independent reindex / delete operations**: a tenant cancellation or schema change doesn't affect other tenants
- **Easier capacity / cost attribution**: per-tenant index size = per-tenant search storage cost
- **Scale**: 100+ small indexes is well within ElasticSearch's comfortable operating range

The trade-off is **more shards in total** (each index has at least 1 primary + 1 replica); ElasticSearch's default behaviour scales to thousands of indexes per cluster without issue.

### Index lifecycle

- **Created** on tenant provisioning by an admin endpoint in `sportlegion_booking` that emits `tenant.created` to RabbitMQ; `sportlegion_search` consumer creates indexes for that tenant
- **Populated** initially by a **bulk reindex job** triggered after tenant creation — pulls data from `sportlegion_booking` HTTP API (catalog endpoints) and indexes
- **Updated** by event consumption — `service.updated`, `trainer.created`, `booking.confirmed`, etc. flow from RabbitMQ to search-service consumer to ElasticSearch
- **Periodic reconciliation** by Airflow DAG (Phase 24) — compares ElasticSearch document counts to Postgres-source counts, alert on drift > 0.1%
- **Deletion** on tenant cancellation — explicit `DELETE /index` once tenant is in `cancelled` state and grace period has passed

### Tokenisation and analysis per locale

Locale-aware text analysis via ElasticSearch analyzers:

| Locale | Analyzer | Notes |
|---|---|---|
| `en-US` | `standard` + lowercase + asciifolding | Default; handles English well |
| `fr-FR` | `french` (Snowball) + lowercase + asciifolding for diacritics | Handles French stemming + accent-folding (é/è/à/ç/ô/ù) |
| `de-DE` | `german` (Snowball) + lowercase + `german_normalization` token filter | Handles German stemming + umlauts (ä/ö/ü) + ß-to-ss normalisation; compound-word splitting available via `decompounder` if needed |
| `it-IT` | `italian` (Snowball) + lowercase + asciifolding for diacritics | Handles Italian stemming + diacritics (à/è/é/ì/ò/ù); elision filter for *l'* / *un'* / *dell'* article-contractions |
| `hi-IN` | the built-in `hindi` language analyzer | Devanagari normalisation via IndicNormalizationFilter + HindiNormalizationFilter + HindiStemmer. **No plugin install required** — it ships in `analysis-common`, which keeps the ElasticSearch image stock. `analysis-icu` (for `icu_tokenizer`) is an optional upgrade if cross-script collation is ever needed, not part of the baseline. Note that Elasticsearch's `nori` plugin is for Korean, not Hindi — an easy mix-up when reaching for a CJK-adjacent analyzer |
| `ru-RU` | `russian` (Snowball stemmer) + lowercase | Built-in; for the Russian-speaking diaspora across all locations |

Multi-language indexes use `ngram`-based fallback for cross-locale fuzzy match. Each tenant's enabled locales determine which analyzer is the primary for that tenant's index.

### Mapping conventions

Each entity type has a versioned mapping. Example for `services` index:

- **`sport_id`** — keyword (exact match for filtering by sport)
- **`location_id`** — keyword
- **`format_code`** — keyword (filter)
- **`title`** — text + analyzer per locale; fields for `keyword` (exact) and `text` (analyzed)
- **`description`** — text + analyzer
- **`price_minor`** — long (range queries: "services under €50")
- **`currency_code`** — keyword
- **`skill_level`** — keyword
- **`tenant_id`** — keyword (defence-in-depth even though index name encodes tenant)
- **`updated_at`** — date
- **`is_published`** — boolean (filter for searchability)

Mappings are version-controlled in `sportlegion_search/elasticsearch/mappings/`; changes go through a reindex flow (create new index with new mapping → reindex → update alias → delete old index).

### Index aliases

Each logical search target uses an **alias** pointing to the current versioned index:

- Alias `sportlegion-services-abc123def456` points to `sportlegion-services-abc123def456-v3` (or whichever current version)

Reindex pattern (per [ElasticSearch zero-downtime reindex](https://www.elastic.co/guide/en/elasticsearch/reference/current/docs-reindex.html)):

1. Create `sportlegion-services-abc123def456-v4` with new mapping
2. Reindex from `v3` to `v4` via ES Reindex API
3. Atomic alias switch: `POST /_aliases` removes alias from `v3`, adds to `v4`
4. Continue dual-writing to both for safety period (24h)
5. Delete `v3` after confirmation

Application code only ever queries the alias — the underlying versioned index is invisible.

### Authentication and authorisation

- **Internal cluster traffic** (between nodes) uses ElasticSearch's transport-layer SSL (auto-generated CA via `bin/elasticsearch-certutil`)
- **Client connections** (search-service to ElasticSearch) use HTTPS + API key authentication
- API keys per service / per role:
  - `search_app_write` — write to all `sportlegion-*` indexes
  - `search_app_read` — read all `sportlegion-*` indexes
  - `admin_search` — special-purpose API key for admin operations (reindex, alias swap)
- **Tenant-scoped searches** at application level: the `sportlegion_search` service constructs queries against the tenant's specific index name from JWT `tnt` claim; ElasticSearch sees only the resolved index

ElasticSearch native RBAC (X-Pack) is **not used** for tenant isolation — tenant isolation is at the application layer (constructing the right index name) plus index-name encoding. Tenant-confused query (e.g. searching tenant_a's index from tenant_b's session) is impossible because the index name is computed from JWT `tnt` server-side.

### Resource sizing per node

Each ElasticSearch node:

- **Heap**: 4-8 GB (max recommended is 50% of host RAM, capped at 32 GB; on 32 GB host, 8 GB heap with ample OS file cache)
- **Disk**: ~80-150 GB allocated to ES data on the RAID 1 volume (per [ADR-0091](0091-disk-reliability-raid1.md))
- **CPU**: 2-4 cores typical load
- **Replication**: 1 primary + 1 replica per shard; with 3 nodes, ES auto-distributes shards for HA

For MVP scale (under 1 GB total search data across all tenants), this is dramatic over-capacity — but the headroom enables tenant growth without re-tiering.

### Failure modes

- **Single ES node failure**: cluster operates with reduced replica count; queries continue from remaining 2 nodes
- **Primary shard on failed node**: ES auto-promotes a replica; index remains available
- **All 3 ES nodes down simultaneously**: search service degrades; **fallback** path queries Postgres source-of-truth catalog directly with simpler matching (no fuzzy, no facets); user-visible result is slower and less relevant but functional
- **Node split-brain**: ES discovery requires majority quorum (2 of 3); minority becomes read-only; rejoins automatically when network heals
- **Index corruption** on one node: ES detects and re-replicates from peer

### Licensing posture

ElasticSearch is offered under three licences at once — **AGPLv3**, Elastic License v2 (ELv2), and SSPL. This deployment takes it under **AGPLv3**, which is OSI-approved; the copyleft obligation and its limit are what make that safe here:

- AGPL §13 reaches a **modified** program that users interact with over a network. `sportlegion_search` runs *stock* ElasticSearch as a separate process and talks to it over HTTP. Our source is not a derivative work of ElasticSearch, and nothing in this repository inherits an obligation to publish because of it.
- The obligation would attach the moment we patch ElasticSearch itself and serve the patched build. We do not, and any proposal to do so has to answer this section first.
- ELv2 gates the paid X-Pack tier. Nothing here touches it: tenant isolation is application-layer index-name computation from the JWT `tnt` claim (see *Per-tenant index strategy* above), **not** X-Pack RBAC, and not document- or field-level security. The subscription-gated feature set is outside the design, so its licence never binds.

**Falsification condition.** Two events flip this decision to OpenSearch, and both are observable rather than a matter of taste: (a) a requirement lands that can only be met by patching ElasticSearch itself, putting our fork under AGPL distribution terms; or (b) a required capability turns out to sit behind ELv2. Absent either, AGPLv3 stock ElasticSearch is the cheaper posture.

### OpenSearch as the alternative

[OpenSearch](https://opensearch.org/) is Apache 2.0 and, since September 2024, is governed by the OpenSearch Software Foundation under the Linux Foundation rather than by a single vendor. Apache 2.0 carries no copyleft at all, which is a genuinely simpler posture than AGPLv3 for anyone who does intend to fork the engine.

It is **not**, however, a drop-in swap, and this ADR does not claim it is. The projects forked at ElasticSearch 7.10 and have diverged since: OpenSearch still tracks the 7.10 API surface, ElasticSearch 8.x/9.x added constructs OpenSearch has no equivalent for (runtime fields being the one this design would miss), and the security API moved from `/_security/*` to `/_plugins/_security/*`. Clients are no longer safely interchangeable across the two. A migration is a real project — reindex, query-layer rewrite, client swap — not a configuration change, and it should be budgeted as one if a falsification condition above ever fires.

### Lightweight alternatives evaluated and rejected

- **Typesense** — open-source, fast, simple. Rejected because: less mature multi-tenant patterns, smaller community, weaker for the multi-locale (Hindi Devanagari analyzer + French/German/Italian/Russian Snowball) analyzers we need
- **Meilisearch** — beautiful DX, fast for simple cases. Rejected because: less powerful for complex faceted queries, less mature at multi-tenant scale
- **Algolia** — managed, excellent DX. Rejected because: cost and vendor lock-in; sensitive data crosses to vendor

### Postgres FTS as fallback

Postgres FTS support is **kept** in `sportlegion_search`'s code base for two reasons:

1. **Emergency fallback** when ElasticSearch is fully unavailable (cluster-wide failure during region outage). The fallback path queries Postgres directly with simpler matching, returns slower but functional results.
2. **Operator scripts** for ad-hoc data exploration, data quality checks, or one-off reindex audits.

Postgres FTS is **not** the primary path. The search service prefers ElasticSearch; falls back only on detected ES failure (configurable via feature flag per [ADR-0034](0034-feature-flags-progressive-delivery.md)).

### Phase B option: Cross-Cluster Replication (CCR)

For multi-region deployment in Phase B/C, ElasticSearch CCR replicates indexes across regional ES clusters. Decision **deferred** — MVP runs single ES cluster across the three hosts. Phase B re-evaluates whether per-region ES clusters with CCR provide meaningful benefit (regional latency optimisation, regional data-residency for index contents) versus the operational complexity.

If Phase B activates regional sharding per [ADR-0087](0087-multi-region-data-residency.md), search indexes follow the same regional partition — tenant data with `home_region=us` gets indexes on US-region ES; EU tenants (`home_region=eu`) on EU-region ES; APAC tenants (`home_region=ap`) on APAC-region ES.

### OpenSearch federation option

If a future Phase C requires separate per-region ES/OpenSearch clusters with cross-cluster query, **OpenSearch's Cross-Cluster Search** (similar to ES CCR) is the canonical answer. Captured as a possible Phase B+ extension.

## Consequences

**Easier:**

- **Mature search platform.** Tokenisation, relevance tuning, facets, autocomplete, "did you mean" — all out-of-the-box capabilities of ElasticSearch.
- **Per-tenant index isolation.** Tenant data in completely separate indexes — strong security signal in addition to the application-layer scoping.
- **Operationally proven scale.** ElasticSearch handles thousands of tenants and billions of documents in production deployments. Plenty of operational headroom.
- **Explicit index lifecycle.** Index strategy, shard sizing, and mapping versioning are decided once and enforced through the alias-based reindex flow — a mapping change is a controlled operation, not an emergency.
- **Multi-locale tokenisation done right.** Devanagari analyzer for Hindi, Snowball for French/German/Italian/Russian — handled via dedicated analyzers. Postgres FTS would have been struggling here.

**Harder:**

- **One more critical service to operate.** ElasticSearch cluster requires monitoring, capacity management, version upgrades, JVM heap tuning. Adds operational surface.
- **Java runtime on each host.** ElasticSearch is JVM-based; adds 4-8 GB heap commitment per host. Within budget per [ADR-0086](0086-capacity-planning-baseline.md), but real overhead.
- **Mapping changes are reindex events.** Adding a new field to a mapping requires reindexing the affected index. The alias-based zero-downtime reindex flow is well-understood but operationally non-trivial.
- **Tenant onboarding is heavier.** Creating a tenant now creates ElasticSearch indexes for each searchable entity — provisioning flow gains ES-create-index calls.
- **CCR / federation is a future investment.** Multi-region search is more complex than multi-region Postgres (which Patroni handles); future Phase B/C work.

## Alternatives considered

### Stick with Postgres FTS (the original ADR-0056 decision)

Decision overruled — see Context for the rationale. ADR-0056 retains its content for historical record and is marked Superseded.

### OpenSearch instead of ElasticSearch from day one

Decision rejected, on capability rather than licence — see *Licensing posture* above for why AGPLv3 costs this design nothing. OpenSearch tracks the ElasticSearch 7.10 API surface, and the multi-locale analyzer work and mapping evolution this service depends on are better served by the 9.x line. Choosing OpenSearch to avoid a copyleft obligation that never attaches would be paying a capability price for an imaginary legal one.

The honest counterweight: Apache 2.0 is unambiguous where AGPLv3 requires the reasoning above to be correct, and some adopters' legal review will stop at the word AGPL regardless of §13's actual scope. That is a real cost of this choice, borne by anyone reusing this architecture inside an organisation with a blanket AGPL policy. For them the swap is available and the divergence above is the bill.

### Algolia (managed)

Decision rejected — sensitive search data (PII in admin user search, payment records in admin booking search) crossing to a managed vendor is an unfavourable trust posture. Plus cost.

### Typesense

Decision rejected — less mature for multi-tenant + multi-locale + faceted-search at scale. Excellent for simple consumer-facing search; insufficient for SportLegion's complexity.

### Meilisearch

Decision rejected — same as Typesense.

### Vespa (Yahoo's open-source search engine)

Powerful, but operationally complex and smaller community. Decision rejected in favour of operational simplicity at the reference deployment's scale.

### Apache Solr

Mature, comparable to ElasticSearch in capability. Decision rejected because:

- ElasticSearch has a larger and more active community in 2026
- Tooling ecosystem (Kibana, Beats, ILM) richer
- Operator familiarity

Solr is a perfectly valid alternative; ElasticSearch wins on ecosystem.

### Vector-only search (Qdrant for everything)

Use Qdrant (already in the stack for AI embeddings per [ADR-0051](0051-qdrant-usage-patterns.md)) for catalog search via embedding-based similarity. Decision rejected because:

- Embedding-based search is great for "fuzzy semantic match" but bad for exact-match filtering ("show me all tennis services in Paris between €10 and €20")
- Faceted aggregation, range filters, locale-aware tokenisation are weak in pure-vector search
- Hybrid (Qdrant for fuzzy semantic + ElasticSearch for filter/facet) is a future option, not a Phase 17 requirement

ElasticSearch + Qdrant for different roles is the right separation; not "Qdrant does everything".
