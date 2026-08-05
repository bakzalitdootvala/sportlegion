"""Typed configuration for the booking service via pydantic-settings.

Loads values from environment variables prefixed ``SPORTLEGION_BOOKING_``.
Secret values referenced here come from the external secret manager per
:doc:`ADR-0038 <../docs/adr/0038-secrets-rotation-policy>`; the ``.env``
file is never the source of production secrets (local development only).

Import convention::

    from sportlegion_booking.config import settings

Timing constants referenced from environment variables follow the
canonical table in :doc:`ADR-0008 <../docs/adr/0008-timing-and-ttl-constants>`.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class BookingSettings(BaseSettings):
    """Configuration for the ``sportlegion_booking`` service.

    Every field has either a default or a mandatory environment variable.
    Missing mandatory values fail application startup — this is by design.
    """

    model_config = SettingsConfigDict(
        env_prefix="SPORTLEGION_BOOKING_",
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
    service_name: str = "sportlegion_booking"

    # -------------------------------------------------------------------------
    # Database — see ADR-0019 and ADR-0031
    # -------------------------------------------------------------------------
    database_url: PostgresDsn = Field(..., description="SQLAlchemy DSN for the write pool")
    database_readonly_url: PostgresDsn | None = Field(
        None, description="SQLAlchemy DSN for the read pool; falls back to primary if unset"
    )
    database_pool_size: int = 20
    database_max_overflow: int = 10
    database_pool_pre_ping: bool = True

    # -------------------------------------------------------------------------
    # Redis — split per ADR-0031 into host-local vs shared
    # -------------------------------------------------------------------------
    redis_local_url: RedisDsn = Field(..., description="Host-local cache, availability, RAG cache")
    redis_shared_url: RedisDsn = Field(
        ..., description="Cross-origin shared state (FSM, refresh-token blocklist, rate limit)"
    )
    redis_socket_timeout_seconds: float = 2.0

    # -------------------------------------------------------------------------
    # Auth — see ADR-0014
    # -------------------------------------------------------------------------
    auth_jwt_signing_key_ref: str = Field(
        ..., description="Secret manager reference (e.g. secrets://jwt/signing/primary)"
    )
    auth_jwt_verification_key_ref: str = Field(
        ..., description="Secret manager reference; includes overlap-window keys"
    )
    auth_access_token_ttl_minutes: int = 15
    auth_refresh_token_ttl_days: int = 30

    # -------------------------------------------------------------------------
    # Booking-specific constants — see ADR-0008
    # -------------------------------------------------------------------------
    booking_hold_expiry_minutes: int = 15
    celery_beat_expire_holds_interval_seconds: int = 60
    availability_cache_ttl_seconds: int = 60

    # -------------------------------------------------------------------------
    # External integrations
    # -------------------------------------------------------------------------
    rabbitmq_url: str = Field(..., description="AMQP URL for sportlegion.events and Celery")
    object_storage_endpoint: str = Field(..., description="MinIO / S3 endpoint URL")
    object_storage_access_key_ref: str
    object_storage_secret_key_ref: SecretStr
    internal_http_timeout_seconds: float = 5.0

    # -------------------------------------------------------------------------
    # Circuit breakers — see ADR-0008
    # -------------------------------------------------------------------------
    pybreaker_failure_threshold: int = 5
    pybreaker_reset_timeout_seconds: int = 60

    # -------------------------------------------------------------------------
    # CORS (web frontend once it exists) — see ADR-0039
    # -------------------------------------------------------------------------
    cors_allowed_origins: list[str] = Field(default_factory=list)


@lru_cache(maxsize=1)
def get_settings() -> BookingSettings:
    """Return the process-wide singleton settings instance.

    Cached via :func:`functools.lru_cache`; avoid re-reading environment on
    every import. Tests that need to override settings patch this function.
    """

    return BookingSettings()  # required-field values come from the environment


settings = get_settings()
