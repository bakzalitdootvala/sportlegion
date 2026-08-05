"""Typed configuration for the search service via pydantic-settings.

Loads values from environment variables prefixed ``SPORTLEGION_SEARCH_``.
Secret values come from HashiCorp Vault per
:doc:`ADR-0077 <../docs/adr/0077-secrets-management-vault>`.

Import convention::

    from sportlegion_search.config import settings
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, PostgresDsn, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class SearchSettings(BaseSettings):
    """Configuration for the ``sportlegion_search`` service.

    Per ADR-0092, ElasticSearch is the primary search engine (per-tenant indexes
    with per-locale analyzers). Postgres FTS is retained only as a legacy
    emergency fallback. The small ``sportlegion_search_db`` on the shared Patroni
    cluster (per ADR-0072) holds operational metadata (search-analytics,
    query-log, reindex-job state), not the search indexes themselves.
    """

    model_config = SettingsConfigDict(
        env_prefix="SPORTLEGION_SEARCH_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # Shared `.env` across nine services — see sportlegion_ai/config.py for
        # why this is `ignore` and where the typo protection moved to.
        extra="ignore",
    )

    # -------------------------------------------------------------------------
    # Runtime
    # -------------------------------------------------------------------------
    environment: Literal["development", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    service_name: str = "sportlegion_search"

    # -------------------------------------------------------------------------
    # Database — see ADR-0072
    # -------------------------------------------------------------------------
    database_url: PostgresDsn = Field(
        ..., description="DSN for sportlegion_search_db (via PgBouncer)"
    )
    database_readonly_url: PostgresDsn | None = None
    database_pool_size: int = 25
    database_max_overflow: int = 10
    database_pool_pre_ping: bool = True

    # -------------------------------------------------------------------------
    # Redis — query result cache + faceted aggregate cache
    # -------------------------------------------------------------------------
    redis_local_url: RedisDsn = Field(..., description="Host-local cache")
    redis_shared_url: RedisDsn = Field(..., description="Shared cross-host coordination")
    redis_socket_timeout_seconds: float = 2.0
    search_result_cache_ttl_seconds: int = 60

    # -------------------------------------------------------------------------
    # RabbitMQ — consumer of indexing events
    # -------------------------------------------------------------------------
    rabbitmq_url: str = Field(..., description="AMQP URL")
    rabbitmq_consumer_prefetch: int = 64

    # -------------------------------------------------------------------------
    # Upstream services
    # -------------------------------------------------------------------------
    booking_api_base_url: HttpUrl = Field(..., description="Internal sportlegion_booking URL")
    internal_http_timeout_seconds: float = 5.0

    # -------------------------------------------------------------------------
    # Vault
    # -------------------------------------------------------------------------
    vault_address: HttpUrl = Field(..., description="Local Vault Agent / cluster address")
    vault_role_id_ref: SecretStr = Field(..., description="AppRole role-id reference")

    # -------------------------------------------------------------------------
    # Search behaviour
    # -------------------------------------------------------------------------
    full_rebuild_cron: str = "0 3 * * 0"  # Sundays 03:00 UTC; switches to Airflow in Phase 24
    enabled_locales: list[str] = Field(
        default_factory=lambda: ["en-US", "fr-FR", "de-DE", "it-IT", "hi-IN", "ru-RU"],
        description="Locales for which per-locale ES analyzers are configured "
        "(5 primary launch locales + ru-RU for the diaspora)",
    )
    p95_latency_target_ms: int = 100  # see ADR-0092

    # -------------------------------------------------------------------------
    # ElasticSearch — primary search backend per ADR-0092
    # -------------------------------------------------------------------------
    elasticsearch_enabled: bool = True
    elasticsearch_hosts: list[HttpUrl] = Field(
        ..., description="ES cluster member URLs (3 nodes typical, on WireGuard mesh per ADR-0089)"
    )
    elasticsearch_api_key_ref: SecretStr = Field(
        ..., description="Vault-templated ES API key with write+read on sportlegion-* indexes"
    )
    elasticsearch_admin_api_key_ref: SecretStr = Field(
        ..., description="Vault-templated ES API key for admin ops (reindex, alias swap)"
    )
    elasticsearch_ca_cert_path: str = "/etc/elasticsearch/ca.crt"
    elasticsearch_verify_certs: bool = True
    elasticsearch_request_timeout_seconds: float = 10.0

    # Index naming convention per ADR-0092: sportlegion-{entity}-{tenant_id}
    elasticsearch_index_name_prefix: str = "sportlegion"
    elasticsearch_index_replicas: int = 1
    elasticsearch_index_shards_default: int = 1  # tenant indexes are typically small

    # Per-locale analyzer mapping (ADR-0092). 'french'/'german'/'italian'/'russian'
    # are ES Snowball-based built-in analyzers; 'hindi' applies Devanagari
    # normalisation (indic-icu / icu_tokenizer + hindi_normalization + hindi_stemmer).
    elasticsearch_analyzer_for_locale: dict[str, str] = Field(
        default_factory=lambda: {
            "en-US": "standard",
            "fr-FR": "french",
            "de-DE": "german",
            "it-IT": "italian",
            "hi-IN": "hindi",
            "ru-RU": "russian",
        }
    )

    # -------------------------------------------------------------------------
    # Postgres FTS — legacy fallback only per ADR-0092
    # Kept enabled by default for emergency fallback when ES is unavailable.
    # Not used in normal operation. Toggle via feature flag if needed.
    # -------------------------------------------------------------------------
    postgres_fts_fallback_enabled: bool = True

    # -------------------------------------------------------------------------
    # Reconciliation — Airflow DAG validates ES doc counts vs Postgres source
    # -------------------------------------------------------------------------
    reconciliation_drift_threshold_basis_points: int = 10  # 0.1% per ADR-0083 / ADR-0092

    # -------------------------------------------------------------------------
    # Circuit breakers
    # -------------------------------------------------------------------------
    pybreaker_failure_threshold: int = 5
    pybreaker_reset_timeout_seconds: int = 60


@lru_cache(maxsize=1)
def get_settings() -> SearchSettings:
    """Return the process-wide singleton settings instance."""

    return SearchSettings()  # required-field values come from the environment


settings = get_settings()
