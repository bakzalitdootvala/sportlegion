"""Catalog and admin search service for SportLegion.

Dedicated service per :doc:`ADR-0071 <../docs/adr/0071-service-decomposition-nine-services>`
to keep search-side schema evolution and read-heavy load decoupled from the
transactional booking core.

ElasticSearch is the primary backend per
:doc:`ADR-0092 <../docs/adr/0092-search-engine-elasticsearch-primary>` —
per-tenant indexes, per-locale analyzers, one three-node cluster across the
three hosts. Postgres FTS (``pg_trgm`` + ``tsvector``) is retained solely as
the emergency fallback for a full-cluster outage, behind a feature flag.

Indexing is event-driven — the service consumes ``service.events``,
``trainer.events``, and ``booking.events`` from RabbitMQ and updates its own
denormalised projections. No direct access to other services' databases.
"""

__version__ = "0.0.1"
