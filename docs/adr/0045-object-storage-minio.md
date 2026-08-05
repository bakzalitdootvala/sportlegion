# 0045. Object storage: MinIO self-hosted with bucket topology and site replication

- **Status:** Proposed
- **Date:** 2026-04-22
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-22 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Several flows in SportLegion need S3-compatible object storage:

- **AI document ingestion** ([DESIGN §Continuous AI ingestion](../DESIGN.md)) stores the original uploaded documents; the RAG pipeline reads them during parse/chunk.
- **User data exports** ([ADR-0021](0021-compliance-posture.md) GDPR-right-to-portability) produce potentially-large JSON dumps; storing them inline in Postgres is wrong.
- **Avatars** — user and trainer profile images. Publicly readable, write-restricted.
- **Database backups** — WAL-G streaming + pgBackRest weekly fulls ([ADR-0019](0019-postgres-ha-patroni-etcd.md)) need durable off-host storage.
- **FT training datasets** ([ADR-0040](0040-fine-tuning-strategy.md)) — age-encrypted JSONL archives of scrubbed training data.
- **SBOM history** ([ADR-0037](0037-dependency-security-and-sbom.md)) — CycloneDX SBOMs per release, archived indefinitely.
- **Batch API I/O** ([ADR-0041](0041-openai-batch-api-for-offline-workflows.md)) — JSONL inputs submitted to OpenAI, result files fetched back.

[ARCHITECTURE.md §Storage](../ARCHITECTURE.md) and [docs/cost-model.md](../cost-model.md) already name MinIO as the choice, but neither fixes the bucket layout, the replication topology under active-active deployment ([ADR-0031](0031-active-active-application-deployment.md)), lifecycle policies, or the backup-of-backups question. Those are the real decisions, and this ADR captures them.

## Decision

### MinIO self-hosted, site-replication across three hosts

Each host in the active-active topology ([ADR-0031](0031-active-active-application-deployment.md)) runs its own single-node MinIO instance. The three instances are bound together via **MinIO site-replication** — an asynchronous, multi-primary replication mode where every site accepts writes and replicates to the others.

This mode fits the access pattern: application instances on each host read and write to their local MinIO (sub-millisecond), and the cross-region consistency is eventual (typical lag under 10 seconds, bounded by WAN throughput). Contrast with distributed MinIO single-cluster across WAN — that would erasure-code every object across all three hosts, producing transcontinental round-trips on every PUT. Wrong trade-off for our scale.

Strong-consistency cases (none identified today) would need a different topology. The ADR's answer to that hypothetical: object-storage consistency is *not* the right place to solve strong consistency. If a flow needs it, Postgres is the answer for that flow's coordination.

**Listener ports: 9100 (S3 API) and 9101 (console)** — deliberately *not* MinIO's upstream defaults 9000/9001. Every host in this topology runs all three of MinIO, ClickHouse and the Portainer Agent, and both defaults are already claimed: 9000 by the ClickHouse native protocol ([ADR-0112](0112-host-hardening-firewall-docker.md)) and 9001 by the Portainer Agent ([ADR-0117](0117-operations-dashboard-stack.md)). Whichever process starts second would fail to bind. ClickHouse's 9000 is the harder one to move — it is baked into client connection strings and the `clickhouse-client` default — so MinIO yields. Both listeners bind to `127.0.0.1` plus the host's WireGuard address only; neither is publicly reachable, and site-replication endpoints are `http://10.0.0.X:9100`.

### Bucket topology

| Bucket | Purpose | Access | Replication | Lifecycle |
| --- | --- | --- | --- | --- |
| `sportlegion-documents` | RAG corpus source files | `sportlegion_booking` writes on admin upload; `sportlegion_ai` reads during ingestion | Full site-replication | Versions retained indefinitely; old versions tier to STANDARD_IA after 90 days |
| `sportlegion-exports` | GDPR right-to-portability JSON dumps | `sportlegion_booking` writes on `GET /v1/me/export` | Full site-replication | **Expire 30 days** after creation per [ADR-0021](0021-compliance-posture.md) |
| `sportlegion-avatars` | User + trainer profile images | `sportlegion_booking` writes on upload; served via Cloudflare CDN with signed URLs | Full site-replication | Keep while user/trainer exists; delete on user soft-delete expiry (30-day grace) |
| `sportlegion-backups` | WAL-G + pgBackRest output | Backup service writes; restore service reads | **Full site-replication + off-MinIO rclone mirror to cold cloud tier** | Retain WAL for 14 days; retain fulls per-tier (daily 14, weekly 8, monthly 12) |
| `sportlegion-ml-datasets` | FT training data, age-encrypted | Training pipeline writes; evaluation pipeline reads | Full site-replication | Indefinite; manual cleanup review quarterly |
| `sportlegion-sbom-history` | Per-release CycloneDX SBOMs | CI writes on release; supply-chain audit reads | Full site-replication | Retain indefinitely |
| `sportlegion-batch-io` | OpenAI Batch API JSONL input/output | AI worker writes + reads | Local-only (no cross-site value) | Delete 7 days after batch `completed_at` |

Bucket naming: `sportlegion-{purpose}`, all lowercase, no hyphens beyond the namespace separator. Matches S3 conventions; consistent prefix makes RBAC policies and replication rules easy to write.

### RBAC at the bucket level

Each bucket has a narrow IAM policy. MinIO uses AWS-compatible policy JSON:

- **`sportlegion_booking` user** — read/write `sportlegion-documents`, `sportlegion-exports`, `sportlegion-avatars`; read-only `sportlegion-sbom-history` (admin viewer).
- **`sportlegion_ai` user** — read-only `sportlegion-documents`; read/write `sportlegion-batch-io`; read-only `sportlegion-ml-datasets` (evaluation pipeline only).
- **`sportlegion_ai_training` user** — read/write `sportlegion-ml-datasets`; explicitly separated from the normal AI service credential so an AI-service compromise does not grant training-data access.
- **`sportlegion_backup` user** — write-only `sportlegion-backups`; restore tooling uses a separately-credentialed user.
- **`sportlegion_ci` user** — write `sportlegion-sbom-history`; nothing else.

Credentials are MinIO access keys stored per [ADR-0038](0038-secrets-rotation-policy.md) in Vault, rotated 90-day, fail-closed on missing.

### Server-side encryption at rest

**All buckets** have SSE-S3 enabled via MinIO KES (Key Encryption Service). Trainer keys live in the external secret manager ([ADR-0038](0038-secrets-rotation-policy.md)); MinIO fetches them at startup and rotates per KES lifecycle. A compromised MinIO disk does not yield plaintext data.

Additional layer for `sportlegion-ml-datasets`: objects there are **additionally age-encrypted** at the application layer before upload (per [ADR-0040](0040-fine-tuning-strategy.md) PII discipline). Two-layer encryption for training data is defence-in-depth against both storage-level and operator-level exposure.

### Signed URLs for direct download

Avatars and selected exports are served via **short-lived presigned URLs** (TTL 15 minutes) that Cloudflare's CDN can cache appropriately. The application generates the URL with its bucket credential; the client gets it in an API response; the browser fetches directly from MinIO. Benefits: application doesn't proxy large files (bandwidth + latency win); CDN edge caching works naturally.

### Integration with the event bus

- `ai.document.uploaded` event ([ADR-0017](0017-rabbitmq-event-bus.md)) carries the MinIO object reference (bucket + key), not the file contents. Consumers fetch from MinIO directly.
- `ai.document.indexed` event includes both the document reference and a content-hash so downstream consumers can verify they got the exact version they were notified about.
- CDC integration ([ADR-0035](0035-analytics-boundary-cdc.md)) carries references to MinIO for any column whose content is large (avoids bloating warehouse rows).

### Backup of MinIO itself

The replication topology protects against single-host failure, not against regional outage of multiple hosts nor logical corruption (a bug that deletes a bucket replicates to all sites). Therefore:

- **`sportlegion-backups`** bucket additionally mirrors to a **cold cloud tier** on a different provider (Backblaze B2 or Cloudflare R2) via `rclone sync`. This is our last line of defence for Postgres backups and must never fail silently — Prometheus alert on lag > 24 hours.
- **`sportlegion-ml-datasets`** and **`sportlegion-sbom-history`** get the same off-site mirror, because their loss would be historically destructive.
- Other buckets rely on site-replication alone; loss is acceptable in catastrophic-regional scenarios.

### Observability

- `minio_bucket_usage_bytes{bucket}` — Prometheus metric via MinIO's built-in exporter.
- `minio_bucket_objects_total{bucket}` — object count.
- `minio_site_replication_lag_seconds{source, target}` — critical metric; alerts on sustained lag > 60 s.
- `minio_requests_total{bucket, method, status}` — usage breakdown.
- `minio_egress_bytes_total{bucket}` — bandwidth accounting for [ADR-0033](0033-cost-model-methodology.md) cost model.

Grafana dashboard `sportlegion-object-storage.json` aggregates the above.

### Disaster recovery

- **Single-host MinIO loss**: site-replication restores the data on the replacement host. Runbook `docs/runbooks/minio-host-restore.md` (to be authored).
- **Logical corruption** (admin deletes a bucket by mistake): site-replication propagates the delete. Recovery comes from the cold-tier mirror for protected buckets; un-protected buckets are non-recoverable. This is documented as an accepted trade-off per bucket.
- **Key loss** (KES trainer key lost): objects are unreadable. KES key backup is part of [ADR-0038](0038-secrets-rotation-policy.md) rotation procedure.

## Consequences

**Easier:**

- Application reads and writes are local-fast; cross-region consistency is eventual, matching the access pattern.
- One object-storage API (S3-compatible), many consumers, clean bucket separation.
- Security posture is first-class: encryption at rest, per-user RBAC, two-layer for sensitive buckets.
- Backup-of-backup protects against catastrophic data loss.

**Harder:**

- Three MinIO instances to operate instead of one; site-replication adds a coordination surface.
- Cold-tier off-MinIO mirror is another ops dependency (rclone, another provider account, another credential to rotate).
- Site-replication is eventually consistent — the pattern must be understood by every consumer writing to one site and expecting to read from another.
- Bucket policies are real IAM documents that drift if not under version control; `ops/minio/policies/` holds them in git.

## Alternatives considered

### Single-node MinIO on primary host

Simplest. Loses on availability (primary host outage → object storage unavailable) and on read latency (non-primary app instances pay WAN for every GET). Wrong for active-active.

### Distributed MinIO single-cluster across three hosts (erasure-coded)

Strong consistency. Single PUT becomes a cross-region coordination with erasure shards going to all three hosts. Latency impact on every object operation is substantial (multi-hundred-ms PUTs). Rejected for user-facing latency.

### Managed S3 (AWS, Backblaze, Cloudflare R2, Wasabi)

Excellent products. Vendor dependency for a cross-cutting concern. Recurring cost. Removes the self-hosted-stack story that is deliberate elsewhere (see [ADR-0018](0018-opentelemetry-collector.md) Collector, [ADR-0034](0034-feature-flags-progressive-delivery.md) Unleash). Managed S3 remains the right answer for commercial deployment; swap in via a config change.

### Store everything in Postgres large-object tables

Works for small volumes. Collapses when a 50 MB document upload joins a booking transaction. Postgres is the source of truth for structured data; object storage is the source of truth for blobs. Mixing them is a classic schema-evolution trap.

### Use file system on each host, no object storage

No HTTP access, no native replication, no lifecycle policies, no RBAC story. The S3 API exists because building these right yourself is not the project's purpose.
