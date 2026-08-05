"""Analytical data platform for SportLegion.

Dedicated service per :doc:`ADR-0071 <../docs/adr/0071-service-decomposition-nine-services>`
covering the full analytics stack: Debezium CDC consumers, ClickHouse warehouse
with raw / staging / marts layers per
:doc:`ADR-0082 <../docs/adr/0082-warehouse-data-layers>`, dbt transformations
per :doc:`ADR-0084 <../docs/adr/0084-dbt-warehouse-transformations>`, Apache
Airflow orchestration per
:doc:`ADR-0085 <../docs/adr/0085-airflow-data-pipeline-orchestration>`,
star schema with SCD Type 2 per
:doc:`ADR-0083 <../docs/adr/0083-warehouse-star-schema-scd2>`.

Reverse-ETL pipelines push warehouse-derived data back to operational services
**only** through their public HTTP APIs, authenticated with service-identity
JWT per :doc:`ADR-0080 <../docs/adr/0080-service-to-service-auth>` —
never directly to other services' databases.

Module subdirectories:

- ``debezium/`` — Debezium connector configurations per source database
- ``dbt/`` — dbt project (models, snapshots, tests, macros, seeds)
- ``airflow/`` — Airflow DAGs across transformation, reverse-ETL,
  reconciliation, ML, and operational categories
"""

__version__ = "0.0.1"
