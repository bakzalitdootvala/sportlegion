"""Typed configuration for the realtime service via pydantic-settings.

Loads values from environment variables prefixed ``SPORTLEGION_REALTIME_``.
Secret values come from HashiCorp Vault per
:doc:`ADR-0077 <../docs/adr/0077-secrets-management-vault>`.

Import convention::

    from sportlegion_realtime.config import settings
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, PostgresDsn, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class RealtimeSettings(BaseSettings):
    """Configuration for the ``sportlegion_realtime`` service.

    Default deployment is Redis-only — no Postgres dependency. Optional
    ``sportlegion_realtime_db`` activates only when persistent
    connection-registry state is genuinely required.
    """

    model_config = SettingsConfigDict(
        env_prefix="SPORTLEGION_REALTIME_",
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
    service_name: str = "sportlegion_realtime"

    # -------------------------------------------------------------------------
    # Optional database — only if persistent connection registry is required
    # -------------------------------------------------------------------------
    database_enabled: bool = False
    database_url: PostgresDsn | None = None
    database_pool_size: int = 5
    database_max_overflow: int = 5
    database_pool_pre_ping: bool = True

    # -------------------------------------------------------------------------
    # Redis — primary store for connection registry (pub/sub)
    # -------------------------------------------------------------------------
    redis_local_url: RedisDsn = Field(..., description="Host-local cache")
    redis_shared_url: RedisDsn = Field(..., description="Shared pub/sub for cross-host fanout")
    redis_socket_timeout_seconds: float = 2.0

    # -------------------------------------------------------------------------
    # RabbitMQ — consumer of service / class / booking events
    # -------------------------------------------------------------------------
    rabbitmq_url: str = Field(..., description="AMQP URL")
    rabbitmq_consumer_prefetch: int = 32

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
    # WebSocket / SSE behaviour
    # -------------------------------------------------------------------------
    ws_max_connections_per_worker: int = 5000
    ws_idle_timeout_seconds: int = 300
    ws_ping_interval_seconds: int = 30
    sse_keepalive_interval_seconds: int = 15

    # -------------------------------------------------------------------------
    # Auth — JWT verification for connection upgrade
    # -------------------------------------------------------------------------
    jwt_verification_key_ref: SecretStr = Field(
        ..., description="Vault-managed reference to JWT verification key"
    )
    jwt_audience: str = "sportlegion-api"
    jwt_algorithms: list[str] = Field(default_factory=lambda: ["RS256"])

    # -------------------------------------------------------------------------
    # Circuit breakers
    # -------------------------------------------------------------------------
    pybreaker_failure_threshold: int = 5
    pybreaker_reset_timeout_seconds: int = 60


@lru_cache(maxsize=1)
def get_settings() -> RealtimeSettings:
    """Return the process-wide singleton settings instance."""

    return RealtimeSettings()  # required-field values come from the environment


settings = get_settings()
