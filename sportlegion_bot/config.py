"""Typed configuration for the Telegram bot service via pydantic-settings.

Loads values from environment variables prefixed ``SPORTLEGION_BOT_``.
Secret values come from the external secret manager per
:doc:`ADR-0038 <../docs/adr/0038-secrets-rotation-policy>`.

Import convention::

    from sportlegion_bot.config import settings
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class BotSettings(BaseSettings):
    """Configuration for the ``sportlegion_bot`` service."""

    model_config = SettingsConfigDict(
        env_prefix="SPORTLEGION_BOT_",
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
    service_name: str = "sportlegion_bot"

    # -------------------------------------------------------------------------
    # Telegram — see ADR-0038 for rotation
    # -------------------------------------------------------------------------
    telegram_bot_token_ref: SecretStr = Field(
        ..., description="Secret manager reference (e.g. secrets://telegram/bot-token)"
    )
    telegram_webhook_secret_ref: SecretStr = Field(
        ..., description="Telegram-provided secret header value for inbound webhook verification"
    )
    telegram_webhook_url: HttpUrl = Field(..., description="Public webhook URL behind Cloudflare")

    # -------------------------------------------------------------------------
    # Upstream booking API — see ADR-0002 service boundaries
    # -------------------------------------------------------------------------
    booking_api_base_url: HttpUrl = Field(
        ..., description="sportlegion_booking HTTPS endpoint (internal)"
    )
    internal_http_timeout_seconds: float = 5.0

    # -------------------------------------------------------------------------
    # Redis — FSM + JWT cache + rate limit
    # -------------------------------------------------------------------------
    redis_local_url: RedisDsn = Field(..., description="Host-local cache")
    redis_shared_url: RedisDsn = Field(
        ..., description="Shared FSM state (see ADR-0031 active-active)"
    )
    redis_socket_timeout_seconds: float = 2.0
    fsm_state_ttl_seconds: int = 30 * 60

    # -------------------------------------------------------------------------
    # Circuit breakers
    # -------------------------------------------------------------------------
    pybreaker_failure_threshold: int = 5
    pybreaker_reset_timeout_seconds: int = 60


@lru_cache(maxsize=1)
def get_settings() -> BotSettings:
    """Return the process-wide singleton settings instance."""

    return BotSettings()  # required-field values come from the environment


settings = get_settings()
