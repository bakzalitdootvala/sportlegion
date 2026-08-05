"""Typed configuration for the notifications service via pydantic-settings.

Loads values from environment variables prefixed ``SPORTLEGION_NOTIFICATIONS_``.
Secret values come from HashiCorp Vault per
:doc:`ADR-0077 <../docs/adr/0077-secrets-management-vault>`.

Import convention::

    from sportlegion_notifications.config import settings
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, PostgresDsn, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class NotificationsSettings(BaseSettings):
    """Configuration for the ``sportlegion_notifications`` service.

    Per ADR-0072, this service owns ``sportlegion_notifications_db`` on the
    shared Patroni cluster. Channel adapters are stubs in the MVP and grow
    real implementations through ROADMAP Phase 13.
    """

    model_config = SettingsConfigDict(
        env_prefix="SPORTLEGION_NOTIFICATIONS_",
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
    service_name: str = "sportlegion_notifications"

    # -------------------------------------------------------------------------
    # Database — see ADR-0072
    # -------------------------------------------------------------------------
    database_url: PostgresDsn = Field(
        ..., description="DSN for sportlegion_notifications_db (via PgBouncer)"
    )
    database_readonly_url: PostgresDsn | None = None
    database_pool_size: int = 15
    database_max_overflow: int = 10
    database_pool_pre_ping: bool = True

    # -------------------------------------------------------------------------
    # Redis — opt-out cache + delivery rate limiter
    # -------------------------------------------------------------------------
    redis_local_url: RedisDsn = Field(..., description="Host-local cache")
    redis_shared_url: RedisDsn = Field(..., description="Shared cross-host coordination")
    redis_socket_timeout_seconds: float = 2.0

    # -------------------------------------------------------------------------
    # RabbitMQ — consumer of inbound events, publisher of notification.events
    # -------------------------------------------------------------------------
    rabbitmq_url: str = Field(..., description="AMQP URL")
    rabbitmq_consumer_prefetch: int = 32

    # -------------------------------------------------------------------------
    # Upstream services
    # -------------------------------------------------------------------------
    booking_api_base_url: HttpUrl = Field(..., description="Internal sportlegion_booking URL")
    internal_http_timeout_seconds: float = 5.0

    # -------------------------------------------------------------------------
    # Vault — secret refs resolve via Vault Agent
    # -------------------------------------------------------------------------
    vault_address: HttpUrl = Field(..., description="Local Vault Agent / cluster address")
    vault_role_id_ref: SecretStr = Field(..., description="AppRole role-id reference")

    # -------------------------------------------------------------------------
    # Channel SDKs — stubs in MVP, real implementations land per ROADMAP Phase 13
    # -------------------------------------------------------------------------
    channel_email_enabled: bool = False
    channel_email_provider: Literal["sendgrid", "ses", "mock"] = "mock"
    channel_email_api_key_ref: SecretStr | None = None
    channel_email_from_address: str = "noreply@sportlegion.example"

    channel_sms_enabled: bool = False
    channel_sms_provider: Literal["twilio", "mock"] = "mock"
    channel_sms_account_sid_ref: SecretStr | None = None
    channel_sms_auth_token_ref: SecretStr | None = None

    channel_push_fcm_enabled: bool = False
    channel_push_fcm_credentials_ref: SecretStr | None = None

    channel_push_apns_enabled: bool = False
    channel_push_apns_key_ref: SecretStr | None = None
    channel_push_apns_team_id: str | None = None
    channel_push_apns_key_id: str | None = None

    channel_whatsapp_business_enabled: bool = False
    channel_whatsapp_business_provider: Literal["gupshup", "direct", "mock"] = "mock"
    channel_whatsapp_business_waba_id_ref: SecretStr | None = None
    channel_whatsapp_business_phone_number_id_ref: SecretStr | None = None
    channel_whatsapp_business_access_token_ref: SecretStr | None = None
    channel_whatsapp_business_app_secret_ref: SecretStr | None = None
    channel_whatsapp_business_webhook_verify_token_ref: SecretStr | None = None

    # -------------------------------------------------------------------------
    # Delivery policy
    # -------------------------------------------------------------------------
    max_retries_per_delivery: int = 3
    retry_initial_backoff_seconds: int = 60
    bounce_blocklist_ttl_days: int = 90

    # -------------------------------------------------------------------------
    # Circuit breakers
    # -------------------------------------------------------------------------
    pybreaker_failure_threshold: int = 5
    pybreaker_reset_timeout_seconds: int = 60


@lru_cache(maxsize=1)
def get_settings() -> NotificationsSettings:
    """Return the process-wide singleton settings instance."""

    return NotificationsSettings()  # required-field values come from the environment


settings = get_settings()
