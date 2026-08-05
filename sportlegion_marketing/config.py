"""Typed configuration for the marketing service via pydantic-settings.

Loads values from environment variables prefixed ``SPORTLEGION_MARKETING_``.
Secret values referenced here come from the external secret manager per
:doc:`ADR-0077 <../docs/adr/0077-secrets-management-vault>`; the ``.env``
file is never the source of production secrets (local development only).

Import convention::

    from sportlegion_marketing.config import settings

The marketing service is the **ninth** SportLegion service per
:doc:`ADR-0107 <../docs/adr/0107-marketing-service-bounded-context>`.
It owns campaign orchestration, audience segmentation, A/B experimentation,
and lifecycle automation — but delegates **all delivery** to
``sportlegion_notifications``.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class MarketingSettings(BaseSettings):
    """Configuration for the ``sportlegion_marketing`` service.

    Every field has either a default or a mandatory environment variable.
    Missing mandatory values fail application startup — this is by design.
    """

    model_config = SettingsConfigDict(
        env_prefix="SPORTLEGION_MARKETING_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # Shared `.env` across nine services — see sportlegion_ai/config.py for
        # why this is `ignore` and where the typo protection moved to.
        extra="ignore",
    )

    # -------------------------------------------------------------------------
    # Runtime environment
    # -------------------------------------------------------------------------
    environment: Literal["development", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    service_name: str = "sportlegion_marketing"

    # -------------------------------------------------------------------------
    # Database — campaigns, audiences, experiments, automation rules,
    # attribution paths. See ADR-0072 (database-per-service).
    # -------------------------------------------------------------------------
    database_url: PostgresDsn = Field(..., description="SQLAlchemy DSN for the write pool")
    database_readonly_url: PostgresDsn | None = Field(
        None, description="SQLAlchemy DSN for the read pool; falls back to primary if unset"
    )
    database_pool_size: int = 15
    database_max_overflow: int = 5
    database_pool_pre_ping: bool = True

    # -------------------------------------------------------------------------
    # Warehouse access for segmentation queries — read-only ClickHouse
    # access to marts. See ADR-0083 (star schema + SCD2).
    # -------------------------------------------------------------------------
    clickhouse_url: str = Field(..., description="ClickHouse HTTP endpoint for segmentation reads")
    clickhouse_username_ref: str = Field(
        ..., description="Vault reference for ClickHouse read-only service account"
    )
    clickhouse_password_ref: SecretStr = Field(
        ..., description="Vault reference for ClickHouse read-only password"
    )
    clickhouse_query_timeout_seconds: int = 30
    clickhouse_max_result_rows: int = 1_000_000  # safety bound for materialised audiences

    # -------------------------------------------------------------------------
    # Redis — audience materialisation cache, experiment variant assignment
    # cache (sticky-by-user), distributed rate limit on campaign send rate
    # -------------------------------------------------------------------------
    redis_local_url: RedisDsn = Field(
        ..., description="Host-local cache for materialised audiences"
    )
    redis_shared_url: RedisDsn = Field(
        ..., description="Cross-origin cache for experiment variant assignments"
    )
    redis_socket_timeout_seconds: float = 2.0
    audience_cache_ttl_seconds: int = 3600  # 1h refresh of materialised audience counts

    # -------------------------------------------------------------------------
    # RabbitMQ — publishes marketing events; consumes from every upstream
    # domain to drive lifecycle automation rules. See ADR-0079 (RMQ topology).
    # -------------------------------------------------------------------------
    rabbitmq_url: str = Field(..., description="AMQP URL for sportlegion.events bus")

    # -------------------------------------------------------------------------
    # Downstream service URLs — internal HTTP calls per ADR-0080 (S2S auth).
    # -------------------------------------------------------------------------
    notifications_service_url: str = Field(
        ..., description="Internal URL for sportlegion_notifications (delivery delegation)"
    )
    booking_service_url: str = Field(
        ..., description="Internal URL for sportlegion_booking (user/profile lookups)"
    )
    warehouse_service_url: str = Field(
        ..., description="Internal URL for sportlegion_warehouse (attribution writeback)"
    )
    internal_http_timeout_seconds: float = 5.0

    # -------------------------------------------------------------------------
    # Auth — see ADR-0014 / ADR-0080
    # -------------------------------------------------------------------------
    auth_jwt_verification_key_ref: str = Field(
        ..., description="Vault reference for JWT verification keys"
    )
    auth_service_jwt_signing_key_ref: str = Field(
        ..., description="Vault reference for issuing service-to-service JWTs"
    )

    # -------------------------------------------------------------------------
    # Campaign engine — frequency caps, quiet hours, A/B test sample sizes.
    # See ADR-0107 (marketing bounded context) for design philosophy.
    # -------------------------------------------------------------------------
    campaign_per_user_frequency_cap_per_week: int = 3
    campaign_quiet_hours_default_start: str = "22:00"  # local time per user
    campaign_quiet_hours_default_end: str = "08:00"
    experiment_min_sample_size_per_variant: int = 1000
    experiment_default_significance_threshold: float = 0.05  # p-value
    experiment_assignment_ttl_days: int = 90  # sticky variant assignment

    # -------------------------------------------------------------------------
    # Attribution — acquisition source -> conversion path.
    # -------------------------------------------------------------------------
    attribution_lookback_window_days: int = 30
    attribution_model: Literal["last_touch", "first_touch", "linear", "time_decay"] = "time_decay"

    # -------------------------------------------------------------------------
    # Third-party analytics integrations (read-only signals)
    # -------------------------------------------------------------------------
    ga4_measurement_id_ref: str | None = Field(
        None, description="Vault reference for Google Analytics 4 measurement ID (optional)"
    )
    ga4_api_secret_ref: SecretStr | None = Field(
        None, description="Vault reference for GA4 API secret (optional)"
    )
    mixpanel_project_token_ref: str | None = Field(
        None, description="Vault reference for Mixpanel project token (optional)"
    )

    # -------------------------------------------------------------------------
    # Feature flags — see ADR-0034
    # -------------------------------------------------------------------------
    flag_lifecycle_automation_enabled: bool = True
    flag_experiments_enabled: bool = True
    flag_attribution_tracking_enabled: bool = True
    flag_audience_materialisation_enabled: bool = True
    flag_external_analytics_sync_enabled: bool = False  # disabled by default

    # -------------------------------------------------------------------------
    # Circuit breakers — see ADR-0008
    # -------------------------------------------------------------------------
    pybreaker_failure_threshold: int = 5
    pybreaker_reset_timeout_seconds: int = 60


@lru_cache(maxsize=1)
def get_settings() -> MarketingSettings:
    """Return the process-wide singleton settings instance.

    Cached via :func:`functools.lru_cache`; avoid re-reading environment on
    every import. Tests that need to override settings patch this function.
    """

    return MarketingSettings()  # required-field values come from the environment


settings = get_settings()
