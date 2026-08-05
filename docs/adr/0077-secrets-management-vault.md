# 0077. Secrets management — HashiCorp Vault self-hosted

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0038](0038-secrets-rotation-policy.md) defines a rotation policy for secrets but does not specify the *backend* that stores them or the mechanism for distributing them to running services. Several distinct categories of secret exist in SportLegion:

1. **Static credentials** — Postgres passwords, RabbitMQ credentials, S3 access keys, third-party API keys (OpenAI, Cohere, Stripe, Garmin OAuth client secret), JWT signing private keys, internal CA private key for inter-host mTLS per [ADR-0080](0080-service-to-service-auth.md).
2. **Dynamic / short-lived credentials** — per-session database credentials with TTL, time-limited tokens for service-to-service authentication.
3. **Encryption keys** — symmetric keys used to encrypt sensitive columns (wearables tokens per [ADR-0064](0064-wearables-integration.md), refresh tokens, future PII).
4. **Certificates** — Cloudflare Origin Certificates per [ADR-0076](0076-edge-architecture-nginx-sidecar.md), inter-host mTLS certificates.
5. **Operational tokens** — Vault tokens themselves, deploy tokens, registry credentials.

Each category has different lifecycle, audit, and access-pattern requirements. Storing them all as environment variables on the host (the naive path) loses:

- **Rotation discipline** — env-vars are baked into deploy artefacts; rotation = full redeploy
- **Audit trail** — no record of which service read which secret when
- **Access control** — every process on the host with the right UID can read every env var
- **Encryption-as-a-service** — encrypting database columns ([ADR-0064](0064-wearables-integration.md)) requires a key, and putting that key in env vars defeats the purpose of encryption-at-rest
- **Dynamic secrets** — short-lived database credentials are impossible without a backend that issues them

Three categories of solution exist:

1. **Cloud-managed services** — AWS Secrets Manager / Google Secret Manager / Azure Key Vault. Excellent if the deployment is mono-cloud. SportLegion's bare-host active-active topology in [ADR-0031](0031-active-active-application-deployment.md) does not align — vendor lock-in for a non-cloud deployment is unwarranted.
2. **Self-hosted secret managers** — HashiCorp Vault, Bitwarden Secrets Manager, OpenBao (Vault fork). Vault is the industry standard with the deepest feature set.
3. **Encrypted-config-in-git** — sops + age, Mozilla SOPS, git-crypt. Cheap and Git-native, but lacks dynamic secrets, audit, and encryption-as-a-service capabilities. Suitable as a *complement* to Vault (for non-runtime config like ops/config files), not a replacement.

The decision needs to commit to a backend and specify how each secret category is handled.

## Decision

**HashiCorp Vault self-hosted** is the secrets backend for SportLegion. Vault runs as a three-node cluster, one node per host in the active-active topology from [ADR-0031](0031-active-active-application-deployment.md), with Raft as the storage backend.

### Vault deployment topology

- **Three-node cluster** with Raft consensus (`storage "raft"` backend), one node per host
- **Quorum requirement**: 2 of 3 nodes must be live for writes; reads continue from any node
- **Replication**: Raft replication is automatic; no separate setup
- **Auto-unseal via Transit seal** — a separate, minimal single-node Vault instance (the **seal Vault**, outside the Raft cluster) exposes a Transit key; the three cluster nodes use it to unseal themselves on boot, so the manual five-key Shamir-share unseal is not needed on every restart of the cluster. Vault's available seal types are AliCloud / AWS / Azure / GCP / OCI KMS, PKCS#11 (HSM, Enterprise-only), and Transit — Transit is the only one that does not drag a cloud-provider key service into a deliberately bare-host deployment. **The chicken-and-egg is shrunk, not eliminated, and we say so explicitly**: the seal Vault itself is unsealed manually with Shamir key shares by two operators. Accepted trade-off — one manual unseal of a single low-traffic instance on cold start, instead of three manual unseals on every routine restart of the cluster. Consequence: the seal Vault is a hard dependency for cluster boot; it is snapshotted separately and its key shares live in the physical safe per the recovery procedure below.
- **TLS termination via Cloudflare Tunnel** — Vault listens on internal interface, Cloudflare Tunnel exposes it to authorised clients without opening any inbound port to the public internet
- **Audit log** to Loki via Vector — every read, every write, every authentication attempt is logged with actor, method, timestamp

### Secret engines used

| Engine | Path prefix | Purpose |
|---|---|---|
| **KV v2** | `secret/` | Static application secrets — Postgres passwords (post-bootstrap), API keys (OpenAI, Cohere, Stripe, etc.), JWT signing keys, S3 credentials, Telegram bot tokens |
| **Database (Postgres)** | `database/` | Dynamic short-lived Postgres credentials per service. Service requests credentials, gets username + password valid for 1 hour, Vault auto-revokes |
| **PKI** | `pki/internal/` | Internal CA for inter-host mTLS per [ADR-0080](0080-service-to-service-auth.md). Issues 90-day certs with auto-rotation |
| **Transit** | `transit/` | Encryption-as-a-service for column encryption (wearable tokens, refresh tokens, sensitive PII). The application sends plaintext to Vault, gets ciphertext back; storage is in app DB. Vault holds the keys; even DB compromise does not yield plaintext |
| **TOTP** | `totp/` | (Future) Multi-factor for admin operations |

### Authentication methods (auth backends)

| Method | Used by |
|---|---|
| **AppRole** | Each application service authenticates with role-id (long-lived) + secret-id (short-lived, rotated). The sidecar Vault Agent handles renewal |
| **userpass** | Initial bootstrap and break-glass admin login (two-person-rule per [ADR-0038](0038-secrets-rotation-policy.md)) |
| **GitHub** | (Future) Developer access to non-production secrets only — read-only on `secret/dev/` paths |

### Vault Agent sidecar

Each service unit on each host runs a **Vault Agent** alongside its Nginx + Uvicorn (per [ADR-0076](0076-edge-architecture-nginx-sidecar.md)). The Vault Agent:

1. **Authenticates** with AppRole using its role-id (provisioned at deploy time, baked into unit config) and a secret-id (short-lived, rotated by deploy pipeline or by Vault's auto-auth response-wrapping)
2. **Renews tokens** automatically — service application never sees the Vault token
3. **Templates secrets** into local files (`/vault/secrets/db_url`, `/vault/secrets/openai_api_key`, etc.) consumed by the application via env vars or file reads
4. **Watches for rotation** — when Vault rotates a secret, agent re-templates the file; application reloads or picks up via SIGHUP/inotify
5. **Renews dynamic database credentials** — service gets a 1-hour Postgres credential, agent renews before expiry, application reconnects with the new credential transparently

Application code reads secrets from local file paths or env vars, with no direct Vault SDK dependency. Agent is the boundary.

### `secrets://` reference format

Every configuration setting whose name ends in `_ref` carries a **reference**, never a value. The reference is the only form of a secret that is allowed to appear in an environment variable, a committed file, a log line, or an admin screen ([ADR-0044](0044-admin-panel-sqladmin-mvp.md)).

```text
secrets://<domain>/<name>[/<qualifier>]
```

- **`<domain>`** — the system the credential belongs to, **not the service that consumes it**: `telegram`, `stripe`, `cohere`, `clickhouse`, `jwt`, `minio`, `vault`. A single credential is frequently read by more than one service, and naming it after one of them makes the other's configuration read like a mistake. Domain-naming also means the reference survives a service being split or renamed.
- **`<name>`** — what the credential is, kebab-case: `bot-token`, `api-key`, `webhook-secret`, `access-key`.
- **`<qualifier>`** — optional, for credentials that come in sets: a rotation slot (`secrets://jwt/signing/primary`), a tenant (`secrets://stripe/beverly-hills`), a role (`secrets://vault/approle/payments-role-id`).

Examples: `secrets://telegram/bot-token`, `secrets://jwt/signing/primary`, `secrets://cohere/api-key`, `secrets://clickhouse/marketing-readonly-password`.

The Vault Agent resolves the reference to a KV v2 path at template time; the mapping from reference to path lives in the agent template, so a Vault path reorganisation does not touch application configuration. `.env.example` at the repository root is the enumerated list of every reference the platform expects.

**Why a scheme rather than a bare path.** `secrets://cohere/api-key` is unmistakably not a credential, at a glance, in a log, in a screenshot, and in a grep. A bare `cohere/api-key` is ambiguous enough that a reviewer has to think, and a value that looks plausible is the one that eventually gets pasted somewhere it should not be.

### Per-service AppRole policies

Each service has its own Vault policy that grants only the secrets it needs:

- `booking_app` policy: `secret/data/booking/*`, `database/creds/booking_app`, `transit/encrypt/booking-pii`, `transit/decrypt/booking-pii`, `pki/issue/booking-cert`
- `payments_app` policy: `secret/data/payments/*`, `database/creds/payments_app`, `transit/encrypt/payments-card-tokens`, `transit/decrypt/payments-card-tokens`
- `notifications_app` policy: `secret/data/notifications/*`, `database/creds/notifications_app`
- `warehouse_app` policy: `secret/data/warehouse/*`, `database/creds/warehouse_app` (plus warehouse-specific cross-DB read credentials managed by the warehouse service itself)
- (and so on for the rest)

A compromised service can extract only its own scope. Cross-service compromise requires compromising multiple AppRoles — defence-in-depth at the secret-access layer.

### Encryption-as-a-Service via Transit engine

For column encryption in `sportlegion_booking` (wearable tokens, refresh tokens) the flow is:

- **Encrypt path**: app generates plaintext (e.g. raw refresh token), POSTs to Vault `transit/encrypt/wearable-tokens` with the plaintext, receives ciphertext, stores ciphertext in DB
- **Decrypt path**: app reads ciphertext from DB, POSTs to Vault `transit/decrypt/wearable-tokens` with the ciphertext, receives plaintext, uses it for the upstream API call, immediately discards
- **Key rotation**: `vault write -f transit/keys/wearable-tokens/rotate` creates a new key version; old ciphertexts continue to decrypt with the old version (transit metadata tracks version per ciphertext); new encryptions use the new version
- **Key rewrap**: optional batch operation to re-encrypt old ciphertexts with the new version key — used when a key version is suspected compromised

The DB never sees plaintext. Vault never sees the DB. Compromise of either does not yield the data; both must be compromised together.

### Bootstrap secrets

There is a bootstrap problem: how does a service get its first AppRole secret-id? Resolved via **response-wrapped delivery**:

1. At deploy time, the deploy pipeline generates a secret-id with `wrap_ttl=5m`. Vault returns a one-time wrapping token, not the secret-id itself.
2. The wrapping token is delivered to the host via the deploy pipeline (via SSH).
3. On the host, Vault Agent unwraps the token (one-time operation) and obtains the secret-id.
4. Vault Agent uses role-id + secret-id to authenticate; obtains a Vault token; begins normal operation.

The wrapping token has no value if intercepted (it's already used by the time interceptor would try). Replay attacks fail.

### Rotation cadence

Per [ADR-0038](0038-secrets-rotation-policy.md):

- **Database dynamic credentials**: 1 hour TTL, automatic renewal
- **JWT signing keys**: 90 days, manual rotation with grace period (old key remains valid for in-flight tokens, new key signs new tokens)
- **API keys (OpenAI, Cohere, Stripe, etc.)**: per-provider policy, manually rotated quarterly or on incident
- **mTLS certificates**: 90 days, auto-rotated by Vault PKI
- **Cloudflare Origin Certs**: 15-year (Cloudflare default), reissued on demand
- **Transit encryption keys**: rotated annually unless compromised; key versions kept indefinitely (cannot decrypt old data otherwise)

### Backup and disaster recovery

- **Raft snapshots** scheduled hourly, stored in S3 with 30-day retention
- **Restore drill** documented in [docs/runbooks/](../runbooks/) — tested quarterly: tear down Vault, restore from snapshot, verify all secrets accessible, verify dynamic credentials still work
- **Key material in the physical safe**: the **Shamir key shares for the seal Vault** (needed on every cold start of the seal Vault, e.g. after full power loss) and the **recovery keys** for the auto-unsealed main cluster (break-glass only, when the Transit path is unavailable)
- **Seal Vault snapshot** taken and stored independently of the main cluster's snapshots — losing both together would leave nothing to unseal with
- **Off-site snapshot copy** to a second cloud (e.g. Backblaze B2) — defence against single-cloud incident

### Audit log

Every Vault operation logs:
- timestamp
- caller (AppRole name, IP)
- request path
- method (read / write / list)
- response code
- request ID

Audit log goes to Loki, with retention of 1 year. Anomalous patterns (a service reading secrets it never read before, a sudden spike in read frequency) trigger alerts.

## Consequences

**Easier:**

- **One discipline for all secrets.** No mix of env vars, JSON config files, baked-in registry credentials. Single source of truth.
- **Rotation is operational, not redeploy-driven.** Database credentials rotate every hour without anyone redeploying. JWT keys rotate without service restart. This is the right cadence for a security-conscious system.
- **Encryption-as-a-service for sensitive columns.** Compromise of Postgres alone yields ciphertext. Compromise of Vault alone yields keys but no data. Both must be compromised — the cost of attack is much higher.
- **Dynamic database credentials are real.** Each service gets a unique Postgres credential per session, valid for an hour. A compromised service's credential expires fast; cannot be used by an attacker for long-term lateral movement.
- **Per-service blast radius.** AppRole-scoped policies mean compromise of one service yields access only to that service's secrets — not the system's.
- **Audit answer is concrete.** "Who read the Stripe API key in the last 24 hours?" is one Loki query.

**Harder:**

- **Operational complexity.** Vault is not trivial to run — three-node Raft cluster, auto-unseal, PKI, audit log, agent on every service. Mitigated by the fact that the agent does most of the work; humans rarely interact with Vault directly except to add new secrets.
- **Dependency on Vault availability.** If Vault is down, services that need new tokens cannot get them. Existing tokens remain valid for their TTL — services keep running. Policy: tokens have generous TTL (1 hour for DB, 24 hours for API keys) to ride out short outages.
- **Bootstrap problem and chicken-and-egg.** The Transit seal does not remove the chicken-and-egg — it shrinks it and moves it somewhere small and rarely touched. The seal Vault still needs a manual Shamir unseal, and until it is up the three cluster nodes cannot auto-unseal. This is accepted deliberately, not glossed over: the manual step happens on cold start only. Losing the seal Vault's Transit key (or enough of its Shamir shares) means the normal unseal path is gone and recovery goes through the recovery keys in the safe.
- **Backup discipline must be strong.** Raft snapshot loss = secret loss = full secret regeneration (rotate every credential, reissue every cert). Off-site copies and quarterly drills are mandatory, not nice-to-have.
- **Initial provisioning script complexity.** Bootstrap Vault, configure secret engines, configure auth methods, write policies, generate per-service AppRoles, generate initial wrapping tokens, distribute to hosts. This is real ops engineering. Mitigated by a Terraform module under `ops/terraform/vault/`.
- **Cost — operational, not licence.** Vault Community Edition is free; Vault Enterprise (HSM, namespaces, performance replication) is not. Community Edition is sufficient for SportLegion at the reference deployment's scale.

## Alternatives considered

### Cloud-managed (AWS Secrets Manager + KMS, etc.)

Excellent if mono-cloud. Decision rejected because SportLegion is bare-host active-active across geographies; cloud lock-in is not aligned with deployment topology. AWS Secrets Manager would tie us to AWS for a service that does not need AWS otherwise.

### Encrypted-config-in-git (sops + age)

Cheap, Git-native, no runtime infrastructure. Decision rejected as the **primary** mechanism because:

- No dynamic database credentials — environments share long-lived passwords forever
- No encryption-as-a-service — column encryption needs a runtime key-server
- Audit story is "who pulled the repo" — much weaker than per-secret access logs
- Rotation is a Git commit + redeploy — not the right cadence for security-sensitive secrets

sops + age may be **complementary** for non-runtime config (Grafana dashboards, infrastructure config, things that change rarely and are reviewed via PR). Captured as a smaller decision in DevOps notes; not part of this ADR.

### OpenBao instead of Vault

OpenBao is the open-source fork of Vault, created when HashiCorp licence-changed Vault to BSL. Decision tentative-Vault, with re-evaluation if HashiCorp licence terms become problematic. OpenBao is API-compatible; migration would be straightforward.

Vault Community Edition's BUSL 1.1 Additional Use Grant permits **production and commercial** use outright; the single restriction is offering the Licensed Work to third parties on a hosted or embedded basis **in competition with IBM's (formerly HashiCorp's) paid versions**. So going commercial is *not* the trigger — running SportLegion as a paid product changes nothing here. The trigger to revisit (OpenBao being the drop-in fork) is only if the platform were ever to offer secrets management as a service to its own tenants, which is not a direction anyone is contemplating.

### Bitwarden Secrets Manager

Bitwarden's developer secrets manager is simpler than Vault, suitable for small teams. Decision rejected because:

- No transit-style encryption-as-a-service
- No dynamic database credentials
- Less operational maturity at the scale of features we need

Suitable for a smaller project; insufficient here.

### Per-service .env files distributed by config-management

Ansible / Salt / Puppet distributing `.env` files to hosts. Decision rejected because:

- Same rotation-via-redeploy problem as encrypted-config
- No dynamic credentials
- No EaaS
- Audit through config-management activity logs is weak

A minimum viable system — but inferior on every axis to Vault.
