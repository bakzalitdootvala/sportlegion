# 0038. Secrets rotation policy

- **Status:** Proposed
- **Date:** 2026-04-20
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-20 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The system handles several classes of sensitive values:

- **JWT signing keys** ([ADR-0014](0014-auth-jwt-rotation.md)) — compromise means attacker can mint valid user tokens.
- **LLM provider API keys** (five providers per [ADR-0024](0024-multi-provider-chat-model-router.md)) — compromise means financial exhaustion and potential data access.
- **Database passwords** (Postgres primary/replica, Redis shared cluster, RabbitMQ) — compromise means data access.
- **Payment provider credentials** (Stripe, Razorpay, Cashfree in future phases) — compromise means financial and PII exposure.
- **Object storage credentials** (MinIO / S3-compatible) — compromise means data read/write.
- **Telegram bot token** — compromise means impersonation of the bot.
- **Webhook signing secrets** (Telegram, payment providers) — compromise lets attacker forge inbound webhooks.
- **SBOM signing keys** ([ADR-0037](0037-dependency-security-and-sbom.md)) — compromise means signed-release forgery.
- **Pseudonymisation HMAC key** ([ADR-0035](0035-analytics-boundary-cdc.md)) — compromise means de-pseudonymisation of warehouse data.

Several of the ADRs touch secrets obliquely; none of them state **when and how each class is rotated, who owns the rotation, what happens during compromise**. That absence is the gap this ADR closes.

"Rotation is important" is not news; the load-bearing part is *a schedule the team commits to, a procedure that does not require the original author, and a compromise response that works at 3 a.m. on a holiday*.

## Decision

### Secrets storage

All secrets live in one of two homes, never in source:

- **SOPS-encrypted files in git** (`ops/secrets/*.enc.yaml`), age-encrypted, decryptable by a short list of operator keys. This covers non-production secrets and operator-accessible production config.
- **An external secret manager** (candidate: HashiCorp Vault self-hosted, or the native secret store of the chosen orchestrator) for production runtime secrets injected into application processes. Applications never read from git-sourced secrets directly; a small agent decrypts SOPS into Vault on deploy, or Vault is authoritative.

Application code reads secrets from environment variables populated at process start by the secret agent. Secrets never touch disk in a decrypted form beyond in-memory process lifetime. `.env.example` holds placeholder names, never values ([CONTRIBUTING.md §Engineering checklist §Security](../../CONTRIBUTING.md)).

### Rotation schedules

| Secret class | Schedule | Overlap window | Ownership |
| --- | --- | --- | --- |
| JWT signing keys (RSA keypair) | 90 days | 7 days (two valid keys during rotation) | Platform |
| LLM provider API keys (each) | 90 days | Seconds (revoke-then-re-issue via provider console) | Platform |
| Postgres application users' passwords | 180 days | Rolling re-pool on each app instance | Platform |
| Redis ACL credentials (shared cluster) | 180 days | 5 minutes (concurrent old+new acceptance) | Platform |
| RabbitMQ user passwords | 180 days | 5 minutes | Platform |
| Payment provider secrets | 90 days, or **immediately** on any suspected compromise | Dual-accept period per provider's API | Platform, coordinated with Payments |
| Object storage access keys | 90 days | 15 minutes (MinIO supports key overlap) | Platform |
| Telegram bot token | 180 days, or immediately on compromise | No overlap — atomic swap | Platform |
| Webhook signing secrets | 365 days, or per provider policy | Per provider's rotation ceremony | Platform |
| SBOM / image signing (cosign keyless via OIDC) | N/A (per-deploy ephemeral) | — | CI |
| Pseudonymisation HMAC key | 365 days, with warehouse re-hash ceremony | Re-hash window = retention period | Data |

The 90-day cadence for authn-adjacent secrets (JWT, LLM providers, payment, object storage) is calibrated on regulator guidance, stated accurately: **PCI DSS 4.0 req. 3.7.4 sets no universal ceiling** — it requires a **cryptoperiod defined by the key owner**, with reference to NIST for how to define it. **NIST SP 800-57 Pt.1 Rev.5** gives the orientation: roughly 1–3 years for signature keys, and up to 2 years for symmetric data-encryption keys. Our 90 days for API credentials is stricter than either figure; industry practice also treats 90 days as the default for API keys, and Google Cloud's default is similar. 180 days for database passwords reflects lower exposure — a compromised DB password is worse than a leaked short-lived API key, but rotating DB passwords is higher operational cost and less frequently actionable.

### Dual-key overlap for zero-downtime rotation

JWT signing keys specifically: the service holds *two valid keys* during the overlap window — the previous one and the new one. Access tokens issued under the previous key remain valid until their TTL expires ([ADR-0008](0008-timing-and-ttl-constants.md) 15 minutes). New access tokens are signed with the new key. After the overlap, the previous key is destroyed.

The implementation is a `kid` claim in the JWT header; the verifier selects the right key by `kid` from a keyring of at most two keys. This is textbook and has no open-ended complexity.

For database credentials the equivalent trick is "new credential accepted *and* old credential accepted simultaneously" for the rotation window; both Postgres and Redis support this via independent user records.

### Compromise response

A secret is *compromised* if it has been exposed in a log, a public repository, a shared screen, a pastebin, or is suspected on any basis. Compromise triggers **immediate** rotation — the schedule above is the worst case, not a ceiling.

Response procedure, by class:

1. **Revoke the old credential** at the provider / auth authority.
2. **Issue the new credential**.
3. **Update Vault / SOPS** with the new value.
4. **Restart the affected process class** to pick up the new value. For live-hot secrets (JWT signing), a no-restart path exists via the Vault watch pattern.
5. **Audit log entry** in `audit_logs` (per [ADR-0011](0011-interaction-log-vs-audit-log.md)) recording who rotated, when, and why.
6. **Scope assessment**: what did the compromised credential protect? Is there any user impact? Was PII reachable? This is the first question asked by the post-mortem ([incident-response.md](../incident-response.md)).
7. **Post-mortem**, SEV1 or SEV2 depending on scope.

The rotation runbook for each class lives in `docs/runbooks/rotate-{class}.md` (to be authored as runbooks are written). Every runbook includes the dual-key overlap procedure where applicable and the verification step.

### Who can rotate

Rotation is a **two-person operation** for production secrets: the initiator proposes the rotation, a second operator reviews, and **CI performs the write** — no human writes a production secret by hand.

**The control lives in git, not in the secret backends:**

1. Rotation is a pull request against `ops/secrets/` (the SOPS-encrypted material plus the rotation manifest).
2. Branch protection on that path requires a second approving review, and the initiator cannot approve their own PR.
3. On merge, a CI job — holding its own Vault AppRole scoped to the rotation paths — writes the new value into Vault and emits the `audit_logs` entry.

That is a mechanical, externally verifiable control that costs nothing on our stack. Two mechanisms it is deliberately **not**, because both are commonly claimed and neither is available to us:

- **Vault Control Groups.** Vault's native "this write requires an approving peer" feature is **Vault Enterprise**. We run Community Edition per [ADR-0077](0077-secrets-management-vault.md), so it simply is not there — a Vault policy cannot enforce two-person approval for us.
- **Cryptographic two-person control in SOPS.** SOPS does not have such a thing. A SOPS file is encrypted to each recipient key independently, so **any single recipient can decrypt and re-encrypt it alone**; re-encryption never requires the reviewer's key. Anyone describing SOPS as enforcing a second pair of eyes is describing a property it does not possess.

Non-production secrets (staging, dev) can be rotated by a single operator.

### Secret scanning in source and logs

- **`gitleaks`** runs in pre-commit and in CI against every diff ([ADR-0037](0037-dependency-security-and-sbom.md) already mentions this). A secret pattern in a commit blocks merge.
- **Log sanitisation** ([ADR-0012](0012-log-payload-sanitisation.md)) rewrites known secret shapes (JWT, provider API key prefixes, Telegram bot tokens, card numbers) as `***` before the log entry is written. This is defence-in-depth: even if a secret somehow leaks into a log statement, it doesn't leave the process.

### Audit

Every rotation is an `audit_logs` row with:

- `action`: `"secret.rotated"`
- `entity_type`: the secret class
- `entity_id`: an identifier for the specific secret (e.g., `"jwt.signing.primary"`)
- `before` / `after`: fingerprints (HMAC of the key, first + last 2 characters of an API key), never the values themselves
- `ip_address`, `user_agent` of the operator
- `reason`: scheduled / compromise / migration

An audit-log query `SELECT * FROM audit_logs WHERE action = 'secret.rotated'` produces a complete history of secret operations.

### Automation vs ceremony

Three levels of automation, per secret class:

- **Fully automated:** LLM provider API keys, image-signing (keyless cosign is already ephemeral). Rotation happens on cron; a human is notified of success/failure.
- **Semi-automated:** JWT signing keys, database passwords. Scripted ceremony with human approval at the apply step.
- **Manual, with runbook:** Payment provider secrets, webhook secrets, pseudonymisation HMAC. Rotation touches external systems (provider consoles) that cannot be automated safely without increasing attack surface.

### Artefacts

- `ops/secrets/` — SOPS-encrypted files, git-versioned.
- `ops/secrets/schedule.yaml` — per-secret rotation dates; a cron checks and alerts on upcoming rotations and overdue ones.
- `docs/runbooks/rotate-*.md` — one per secret class, authored when the runbook directory is populated.
- `docs/security/verifying-releases.md` — overlap with [ADR-0037](0037-dependency-security-and-sbom.md) on image signing.
- Grafana dashboard `sportlegion-secret-hygiene.json` — upcoming rotations, overdue rotations (should always be zero), last-rotated timestamps.

## Consequences

**Easier:**

- Every secret class has a named owner and a schedule; "when was this last rotated" has an answer.
- Compromise response is procedural, not improvisational.
- Audit log makes it possible to reconstruct the state of secrets at any past point.
- Zero-downtime rotation via dual-key overlap means routine rotations do not become incidents.

**Harder:**

- Rotation is real work. Even well-automated, the cadence introduces recurring tasks. The schedule is calibrated to balance burden and risk, not to minimise either.
- External secret-manager infrastructure (Vault) adds one more stateful system to operate, monitor, and back up. It becomes itself a high-value target.
- The two-person operation slows compromise response slightly. Worth the trade-off — unreviewed secret changes are how new compromises get created in response to existing ones.

## Alternatives considered

### Environment variables checked into `.env` files (local only) + manual rotation when needed

Current baseline implicitly. Fails on audit, fails on schedule discipline, fails on compromise response.

### Cloud-native secret manager (AWS Secrets Manager, GCP Secret Manager, Doppler)

Strong products. Rejected on the same grounds as the [ADR-0024](0024-multi-provider-chat-model-router.md) reasoning on LLM vendors: a cloud secret manager anchors the platform to one provider's IAM model, while these rotation procedures have to run on bare hosts across three regions and stay usable when that provider is the thing that is down. A commercial deployment would reasonably swap in.

### Zero-rotation ("long-lived keys are fine if they're strong")

Rejected on defence-in-depth grounds. Even strong secrets benefit from bounded lifetime; compromise windows narrow mechanically.

### One-week rotation for everything

Over-rotation is a real failure mode — excess rotation increases the chance of an operator error during rotation, which is itself a compromise vector. The cadences above are calibrated; tightening them all to a week would buy marginal security at the cost of frequent operational risk.
