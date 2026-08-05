"""Typed configuration for the AI / RAG service via pydantic-settings.

Loads values from environment variables prefixed ``SPORTLEGION_AI_``.
Secret values come from the external secret manager per
:doc:`ADR-0038 <../docs/adr/0038-secrets-rotation-policy>`.

Import convention::

    from sportlegion_ai.config import settings
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AISettings(BaseSettings):
    """Configuration for the ``sportlegion_ai`` service.

    Provider keys are loaded only if the corresponding provider is enabled;
    a missing key for an enabled provider fails startup. This composes with
    :doc:`ADR-0024 <../docs/adr/0024-multi-provider-chat-model-router>`'s
    fail-closed factory.
    """

    model_config = SettingsConfigDict(
        env_prefix="SPORTLEGION_AI_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # Nine services share one `.env` in local development, so this source
        # always sees eight other prefixes. `extra="forbid"` rejects them —
        # pydantic-settings raises on any dotenv key no field consumes — which
        # makes a shared file impossible. The typo protection `forbid` would
        # give is recovered, and improved on, by tests/test_env_example.py:
        # it fails in CI when a key does not map to a declared field, instead
        # of at process start on one machine.
        extra="ignore",
    )

    # -------------------------------------------------------------------------
    # Runtime
    # -------------------------------------------------------------------------
    environment: Literal["development", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    service_name: str = "sportlegion_ai"

    # -------------------------------------------------------------------------
    # LLM providers — see ADR-0024 multi-provider routing
    # -------------------------------------------------------------------------
    provider_openai_enabled: bool = True
    provider_openai_api_key_ref: SecretStr | None = None

    provider_anthropic_enabled: bool = True
    provider_anthropic_api_key_ref: SecretStr | None = None

    provider_google_enabled: bool = True
    provider_google_api_key_ref: SecretStr | None = None

    provider_deepseek_enabled: bool = False
    provider_deepseek_api_key_ref: SecretStr | None = None
    provider_deepseek_base_url: HttpUrl | None = None

    provider_xai_enabled: bool = False
    provider_xai_api_key_ref: SecretStr | None = None
    provider_xai_base_url: HttpUrl | None = None

    # -------------------------------------------------------------------------
    # Reranker — see ADR-0043
    # -------------------------------------------------------------------------
    cohere_api_key_ref: SecretStr = Field(..., description="Cohere Rerank API")
    bge_reranker_fallback_url: HttpUrl = Field(
        ..., description="Internal HTTP endpoint for self-hosted BGE fallback"
    )

    # -------------------------------------------------------------------------
    # Vector store
    # -------------------------------------------------------------------------
    qdrant_url: HttpUrl = Field(..., description="Qdrant HTTPS URL")
    qdrant_api_key_ref: SecretStr | None = None

    # -------------------------------------------------------------------------
    # Object storage (for RAG corpus + batch API I/O) — see ADR-0045
    # -------------------------------------------------------------------------
    object_storage_endpoint: HttpUrl = Field(..., description="MinIO / S3 endpoint")
    object_storage_access_key_ref: SecretStr
    object_storage_secret_key_ref: SecretStr

    # -------------------------------------------------------------------------
    # Upstream booking API — see ADR-0002
    # -------------------------------------------------------------------------
    booking_api_base_url: HttpUrl = Field(..., description="sportlegion_booking internal URL")

    # -------------------------------------------------------------------------
    # RabbitMQ — for AI ingestion + batch events
    # -------------------------------------------------------------------------
    rabbitmq_url: str = Field(..., description="AMQP URL")

    # -------------------------------------------------------------------------
    # Redis — host-local cache only; shared state is mostly booking-side
    # -------------------------------------------------------------------------
    redis_local_url: RedisDsn
    redis_socket_timeout_seconds: float = 2.0
    rag_cache_ttl_seconds: int = 60 * 60 * 24  # 24h per ADR-0008

    # -------------------------------------------------------------------------
    # Langfuse — LLM observability, see ADR-0022
    # -------------------------------------------------------------------------
    langfuse_host: HttpUrl | None = None
    langfuse_public_key_ref: SecretStr | None = None
    langfuse_secret_key_ref: SecretStr | None = None

    # -------------------------------------------------------------------------
    # Circuit breakers
    # -------------------------------------------------------------------------
    pybreaker_failure_threshold: int = 5
    pybreaker_reset_timeout_seconds: int = 60


@lru_cache(maxsize=1)
def get_settings() -> AISettings:
    """Return the process-wide singleton settings instance."""

    return AISettings()  # required-field values come from the environment


settings = get_settings()
