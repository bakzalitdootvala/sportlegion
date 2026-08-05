# 0047. Telegram webhook ingress for the bot service

- **Status:** Proposed
- **Date:** 2026-04-22
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-22 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

`sportlegion_bot` is an [aiogram](https://docs.aiogram.dev)-based Telegram bot. Telegram offers two ingress modes:

1. **Long-polling** — the bot process calls `getUpdates` continuously; Telegram returns new updates.
2. **Webhook** — Telegram POSTs each update to an HTTPS endpoint we expose.

Our deployment is active-active across three hosts ([ADR-0031](0031-active-active-application-deployment.md)). Long-polling is **fundamentally incompatible** with that topology: `getUpdates` locks to a single consumer per bot token. If three replicas poll the same token, Telegram serialises them — two replicas always idle, and the "poller" becomes a single point of failure that also defeats the geo-steering that Cloudflare's LB performs for every other service ([ADR-0031](0031-active-active-application-deployment.md)).

Webhooks route naturally through the LB: Telegram POSTs to the bot's public URL, Cloudflare steers to the nearest healthy origin, any of the three replicas can handle the update. That matches the rest of our ingress story.

## Decision

### Production: webhook only

- Public URL: `https://bot.sportlegion.example/v1/hooks/telegram`. Path-versioned per [ADR-0036](0036-api-versioning-and-deprecation.md) so that a future breaking change to our webhook-handler contract (rare, but possible when aiogram majors change) is an explicit `/v2/...` migration.
- Every update carries the `X-Telegram-Bot-Api-Secret-Token` header; aiogram's `WebhookRequestHandler` validates it against the secret stored in Vault (referenced via `SPORTLEGION_BOT_WEBHOOK_SECRET_REF`) before dispatching. Mismatch → 403, no processing, counter `bot_webhook_secret_mismatch_total` increments. Secret is rotated per [ADR-0038](0038-secrets-rotation-policy.md) on the 180-day cadence.
- Cloudflare WAF: rule set to accept `/v1/hooks/telegram` only from Telegram's published CIDR ranges. Non-Telegram sources get dropped at the edge before they reach the origin. IP allowlist is belt-and-braces on top of the secret header — defence in depth.
- TLS: Cloudflare-fronted; no self-signed certs (Telegram's "self-signed cert upload" is a legacy mode, unused here).
- `setWebhook` runs as an idempotent deploy step — bot startup issues the call if the current webhook info doesn't match the expected URL + secret. Safe to re-run.

### Development: long-polling via feature flag

- `SPORTLEGION_BOT_INGRESS_MODE=polling` for local dev — no ngrok setup required for most work.
- `SPORTLEGION_BOT_INGRESS_MODE=webhook` + ngrok URL for integration testing against real Telegram.
- The two codepaths share the same dispatcher; the difference is purely the transport layer.
- Dev-only; in prod the mode is hard-coded via config validator (`mode=polling` in non-dev env → refuse to boot).

### Active-active: three replicas behind one webhook URL

- All three origins run the bot process. Cloudflare LB routes each update to one replica based on geo-proximity and health.
- Update processing must be idempotent at the replica level, because Telegram retries a delivery up to 2× with backoff if it doesn't get a 2xx within ~60 seconds, and the LB may route the retry to a different origin.
- Idempotency via a Postgres table `processed_updates`:
  ```sql
  CREATE TABLE processed_updates (
      update_id    BIGINT PRIMARY KEY,
      received_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
      replica_id   TEXT NOT NULL,
      status       TEXT NOT NULL  -- 'processing' | 'done' | 'failed'
  );
  CREATE INDEX ON processed_updates (received_at) WHERE status = 'processing';
  ```
  Handler flow:
  1. `INSERT ... ON CONFLICT (update_id) DO NOTHING RETURNING update_id`.
  2. If no row returned → duplicate, counter `bot_update_duplicate_total` increments, reply 200 to Telegram to stop retry storm, drop.
  3. If row returned → process, then `UPDATE ... SET status = 'done'`.
  Retention: daily job deletes rows older than 7 days. Disk growth is bounded.
- `update_id` is Telegram-assigned and monotonically increases per bot; treating it as the dedupe key is safe.
- Why Postgres over Redis for dedupe: Postgres is the durable source of truth already on the critical path (a bot reply creates a row). Adding a second ephemeral store just for dedupe would make the "did we process this update?" question ambiguous after a Redis failover. Postgres dedupe rides with our existing HA story ([ADR-0019](0019-postgres-ha-patroni-etcd.md)).

### FSM state on shared Redis

- aiogram FSM storage → shared Redis (not local). Required because a conversation that started on host A may see its next message routed to host B.
- Storage key namespace: `bot:fsm:{chat_id}:{user_id}`. TTL 24h — conversations naturally drift, old states shouldn't haunt the bot.
- Conversation isolation: a user's state is per-chat-per-user, which is aiogram's default; explicit so future contributors don't "optimise" it.

### Reply path and Telegram rate limits

- Telegram limits *outbound* (bot → Telegram): 30 messages/second global per bot, 1 message/second per chat, 20 messages/minute per group. Inbound (Telegram → us) has no Telegram-side limit.
- aiogram's built-in rate-limit middleware is enabled with a token-bucket per chat; a global token bucket wraps the Telegram API client at 30 msg/s.
- Retry policy for outbound API calls: 3 attempts with exponential backoff (100ms, 500ms, 2s). After 3× `RetryAfter` or network failure, we log and drop — the user-visible impact is "bot didn't reply," which the user handles naturally by retrying. We do **not** queue-and-replay, which would turn transient glitches into a delayed-reply avalanche after a Telegram outage.
- Webhook handler itself returns 200 quickly (under 100ms). Expensive work (LLM calls, RAG retrieval, DB writes beyond the dedupe row) is dispatched to a worker task via Celery on the RabbitMQ broker ([ADR-0017](0017-rabbitmq-event-bus.md)). This keeps Telegram's retry window comfortable even under LLM latency spikes.

### Media uploads

- Inbound media (photos, documents from users) → streamed to MinIO `uploads` bucket per [ADR-0045](0045-object-storage-minio.md). Bot handler receives `file_id`, calls `bot.get_file`, streams to MinIO, stores `(file_id, s3_key, content_type)` in Postgres.
- No media in Postgres BLOB columns. Ever.

### Observability

- `bot_webhook_updates_total{type}` — counter by update type (`message`, `callback_query`, `edited_message`, etc.).
- `bot_update_processing_duration_seconds{handler}` — histogram.
- `bot_update_duplicate_total` — Redis dedupe hit counter.
- `bot_outbound_api_errors_total{method, error_class}` — Telegram API failures.
- `bot_webhook_secret_mismatch_total` — should be 0 in steady state; non-zero is a probe or a misconfigured rotation.
- OTel trace: webhook entry creates a root span with `telegram.update_id`, `telegram.chat_id` (hashed for PII per [ADR-0012](0012-log-payload-sanitisation.md)), `telegram.update_type`.

## Consequences

**Easier:**
- Active-active just works — no single-polling replica bottleneck.
- Lower message-to-reply latency (Telegram pushes to us rather than us polling every few seconds).
- Integrates with the rest of our ingress (Cloudflare, WAF, TLS, OTel).

**Harder:**
- Dev setup requires either `polling` mode flag or ngrok/cloudflared tunnel for true webhook testing.
- Rotating the webhook secret is a two-step operation (update secret in Vault, `setWebhook` with the new token) — easy to get wrong without the deploy step automation.
- Bot writes into `processed_updates` on every inbound; that is one extra transaction per update. Bounded by Telegram's inbound rate, which is itself small compared to any other Postgres hot path.

## Alternatives considered

### Long-polling in production

Simplest — no public endpoint needed, no TLS, no secret rotation. But single-replica only per bot token; incompatible with active-active; higher tail latency. **Rejected.**

### Per-host webhook URLs with separate bot tokens

Three bots, three URLs. Each region has its own token, its own webhook. Sidesteps the geo-steering problem but gives users three different bot handles (@SportLegionEU, @SportLegionAS, @SportLegionUS), splits FSM state across tokens, and turns an operational simplification into a product headache. **Rejected.**

### Hybrid: one replica polls, two replicas wait

One region holds the poller role, the other two replicate its state. Collapses the active-active story into a silent active-standby: the poller region's outage drops bot ingress. The complexity of failing over the poller exceeds the complexity of webhooks. **Rejected.**

### Firebase Cloud Messaging or other push bridges

Would add a dependency for no payoff in this use case. **Rejected.**
