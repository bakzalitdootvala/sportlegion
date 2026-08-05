"""Typed configuration for the payments service via pydantic-settings.

Loads values from environment variables prefixed ``SPORTLEGION_PAYMENTS_``.
Secret values come from HashiCorp Vault per
:doc:`ADR-0077 <../docs/adr/0077-secrets-management-vault>` via the local
Vault Agent sidecar, which templates them into mounted files referenced
from these settings (``*_ref`` fields).

Import convention::

    from sportlegion_payments.config import settings
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, PostgresDsn, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class PaymentsSettings(BaseSettings):
    """Configuration for the ``sportlegion_payments`` service.

    Per ADR-0072, this service owns its own database
    (``sportlegion_payments_db``) on the shared Patroni cluster. Per ADR-0071,
    it is the only service that holds canonical PaymentIntent / Subscription
    lifecycle state — booking carries reference rows synchronised via events.
    """

    model_config = SettingsConfigDict(
        env_prefix="SPORTLEGION_PAYMENTS_",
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
    service_name: str = "sportlegion_payments"

    # -------------------------------------------------------------------------
    # Database — see ADR-0072 database-per-service
    # -------------------------------------------------------------------------
    database_url: PostgresDsn = Field(
        ..., description="DSN for sportlegion_payments_db (via PgBouncer)"
    )
    database_readonly_url: PostgresDsn | None = None
    database_pool_size: int = 15
    database_max_overflow: int = 10
    database_pool_pre_ping: bool = True

    # -------------------------------------------------------------------------
    # Redis — host-local for idempotency cache, shared for cross-host coordination
    # -------------------------------------------------------------------------
    redis_local_url: RedisDsn = Field(..., description="Host-local cache")
    redis_shared_url: RedisDsn = Field(..., description="Shared idempotency / lock store")
    redis_socket_timeout_seconds: float = 2.0

    # -------------------------------------------------------------------------
    # RabbitMQ — publishes payment.events / subscription.events per ADR-0078
    # -------------------------------------------------------------------------
    rabbitmq_url: str = Field(..., description="AMQP URL for payment.events publishing")

    # -------------------------------------------------------------------------
    # Service identity (Vault-issued JWT per ADR-0080)
    # -------------------------------------------------------------------------
    service_identity_jwt_audience: str = "sportlegion-payments"
    booking_api_base_url: HttpUrl = Field(..., description="Internal sportlegion_booking URL")
    internal_http_timeout_seconds: float = 10.0

    # -------------------------------------------------------------------------
    # Vault — every secret reference resolves through the Vault Agent
    # -------------------------------------------------------------------------
    vault_address: HttpUrl = Field(..., description="Local Vault Agent / cluster address")
    vault_role_id_ref: SecretStr = Field(..., description="AppRole role-id reference (Vault Agent)")

    # -------------------------------------------------------------------------
    # Provider stubs — concrete keys are loaded only when provider is enabled
    # -------------------------------------------------------------------------
    provider_stripe_enabled: bool = False
    provider_stripe_api_key_ref: SecretStr | None = None
    provider_stripe_webhook_secret_ref: SecretStr | None = None
    # SEPA Direct Debit is a Stripe payment method (not a separate provider),
    # enabled across the three EU launch locations per ADR-0068.
    provider_stripe_sepa_debit_enabled: bool = False

    provider_razorpay_enabled: bool = False
    provider_razorpay_key_id_ref: SecretStr | None = None
    provider_razorpay_key_secret_ref: SecretStr | None = None
    provider_razorpay_webhook_secret_ref: SecretStr | None = None

    provider_cashfree_enabled: bool = False
    provider_cashfree_app_id_ref: SecretStr | None = None
    provider_cashfree_secret_key_ref: SecretStr | None = None
    provider_cashfree_webhook_secret_ref: SecretStr | None = None

    provider_mock_enabled: bool = True  # default for dev / tests

    # -------------------------------------------------------------------------
    # Webhook idempotency
    # -------------------------------------------------------------------------
    webhook_idempotency_window_days: int = 30

    # -------------------------------------------------------------------------
    # Reconciliation cadence — daily job comparing provider state vs DB
    # -------------------------------------------------------------------------
    reconciliation_drift_threshold_basis_points: int = 10  # 0.1%

    # -------------------------------------------------------------------------
    # Circuit breakers
    # -------------------------------------------------------------------------
    pybreaker_failure_threshold: int = 5
    pybreaker_reset_timeout_seconds: int = 60


@lru_cache(maxsize=1)
def get_settings() -> PaymentsSettings:
    """Return the process-wide singleton settings instance."""

    return PaymentsSettings()  # required-field values come from the environment


settings = get_settings()
