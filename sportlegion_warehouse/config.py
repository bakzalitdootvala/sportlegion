"""Typed configuration for the warehouse service via pydantic-settings.

Loads values from environment variables prefixed ``SPORTLEGION_WAREHOUSE_``.
Secret values come from HashiCorp Vault per
:doc:`ADR-0077 <../docs/adr/0077-secrets-management-vault>`.

Import convention::

    from sportlegion_warehouse.config import settings
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, PostgresDsn, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class WarehouseSettings(BaseSettings):
    """Configuration for the ``sportlegion_warehouse`` service.

    Per ADR-0072, this service owns ``sportlegion_warehouse_metadata_db``
    (Airflow / dbt internal state) on the shared Patroni cluster. The actual
    analytical data lives in ClickHouse (raw / staging / marts databases),
    not in Postgres.
    """

    model_config = SettingsConfigDict(
        env_prefix="SPORTLEGION_WAREHOUSE_",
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
    service_name: str = "sportlegion_warehouse"

    # -------------------------------------------------------------------------
    # Postgres metadata DB — Airflow + dbt run artefacts (ADR-0072 + ADR-0085)
    # -------------------------------------------------------------------------
    metadata_database_url: PostgresDsn = Field(
        ..., description="DSN for sportlegion_warehouse_metadata_db"
    )
    metadata_database_pool_size: int = 10
    metadata_database_max_overflow: int = 5
    metadata_database_pool_pre_ping: bool = True

    # -------------------------------------------------------------------------
    # ClickHouse — raw / staging / marts databases per ADR-0082
    # -------------------------------------------------------------------------
    clickhouse_host: str = Field(..., description="ClickHouse cluster host")
    clickhouse_port: int = 8443
    clickhouse_secure: bool = True
    clickhouse_username_ref: SecretStr = Field(..., description="Vault-templated username")
    clickhouse_password_ref: SecretStr = Field(..., description="Vault-templated password")
    clickhouse_database_raw: str = "sportlegion_warehouse_raw"
    clickhouse_database_staging: str = "sportlegion_warehouse_staging"
    clickhouse_database_intermediate: str = "sportlegion_warehouse_intermediate"
    clickhouse_database_marts: str = "sportlegion_warehouse_marts"

    # -------------------------------------------------------------------------
    # Read-replica DSNs of source services — used by Debezium connectors and
    # by reconciliation jobs only. The warehouse service itself never reads
    # these directly from application code; reads go through events and CDC.
    # -------------------------------------------------------------------------
    source_booking_replica_url: PostgresDsn = Field(
        ..., description="Read-only replica of booking_db"
    )
    source_payments_replica_url: PostgresDsn = Field(
        ..., description="Read-only replica of payments_db"
    )
    source_notifications_replica_url: PostgresDsn = Field(
        ..., description="Read-only replica of notifications_db"
    )
    source_search_replica_url: PostgresDsn = Field(
        ..., description="Read-only replica of search_db"
    )

    # -------------------------------------------------------------------------
    # Redis — for Airflow XCom small-payload backend if used
    # -------------------------------------------------------------------------
    redis_local_url: RedisDsn = Field(..., description="Host-local cache")
    redis_socket_timeout_seconds: float = 2.0

    # -------------------------------------------------------------------------
    # RabbitMQ — Airflow CeleryExecutor broker (separate vhost) +
    # CDC event ingestion exchange per ADR-0079
    # -------------------------------------------------------------------------
    rabbitmq_url: str = Field(..., description="AMQP URL for cdc.events ingestion")
    rabbitmq_airflow_url: str = Field(
        ..., description="AMQP URL for Airflow Celery broker (vhost=airflow)"
    )

    # -------------------------------------------------------------------------
    # Upstream services for reverse-ETL HTTP calls per ADR-0080
    # -------------------------------------------------------------------------
    booking_api_base_url: HttpUrl = Field(..., description="Internal sportlegion_booking URL")
    notifications_api_base_url: HttpUrl = Field(
        ..., description="Internal sportlegion_notifications URL"
    )
    internal_http_timeout_seconds: float = 30.0  # batch ETL work tolerates longer waits

    # -------------------------------------------------------------------------
    # Vault
    # -------------------------------------------------------------------------
    vault_address: HttpUrl = Field(..., description="Local Vault Agent / cluster address")
    vault_role_id_ref: SecretStr = Field(..., description="AppRole role-id reference")

    # -------------------------------------------------------------------------
    # dbt
    # -------------------------------------------------------------------------
    dbt_project_dir: str = "sportlegion_warehouse/dbt"
    dbt_profiles_dir: str = "/etc/sportlegion/dbt"  # Vault Agent renders profile here
    dbt_target_name: Literal["dev", "ci", "prod"] = "dev"

    # -------------------------------------------------------------------------
    # Airflow
    # -------------------------------------------------------------------------
    airflow_home: str = "/var/lib/airflow"
    airflow_dags_dir: str = "sportlegion_warehouse/airflow/dags"
    airflow_executor: Literal["LocalExecutor", "CeleryExecutor"] = "CeleryExecutor"
    airflow_webserver_url: HttpUrl | None = None

    # -------------------------------------------------------------------------
    # Reconciliation & data quality
    # -------------------------------------------------------------------------
    reconciliation_drift_threshold_basis_points: int = 10  # 0.1% per ADR-0083
    pii_hmac_key_ref: SecretStr = Field(
        ..., description="HMAC-SHA256 key for staging-layer PII hashing per ADR-0082"
    )

    # -------------------------------------------------------------------------
    # Circuit breakers
    # -------------------------------------------------------------------------
    pybreaker_failure_threshold: int = 5
    pybreaker_reset_timeout_seconds: int = 60


@lru_cache(maxsize=1)
def get_settings() -> WarehouseSettings:
    """Return the process-wide singleton settings instance."""

    return WarehouseSettings()  # required-field values come from the environment


settings = get_settings()
