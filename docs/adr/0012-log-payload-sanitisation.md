# 0012. Sanitising payloads before they reach the logs

- **Status:** Proposed
- **Date:** 2026-04-07
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-07 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Structured logs are a primary debugging surface. Every request carries a fingerprint into Loki: the endpoint, the user, the parameters, the response shape. That same surface is also the quickest way to accidentally leak credentials — a refresh token in a `POST /v1/auth/refresh` body, an `Authorization: Bearer ...` header on a server-to-server call, a Telegram bot token inside a webhook's payload, a password on a login that for some reason was logged at DEBUG.

Retroactively finding and scrubbing secrets in Loki is unpleasant. The log volume is large, the retention is long, and the blast radius of "someone pulled last week's logs" is whatever the leak window was. The defensive answer is to never let the sensitive field enter the log in the first place.

Two common failure modes to prevent:

1. **Unintended DEBUG log of a full request.** A developer adds `logger.debug("request body: %s", body)` during investigation and forgets to remove it. The log level is raised in staging, the debug line emits, the body contains a password. Policy cannot prevent this; a sanitising layer can.
2. **Framework-level logs of third-party calls.** The HTTP client library logs request headers at DEBUG, the AMQP library logs connection strings at INFO, a mis-configured FastAPI middleware echoes a full request. Each library has its own idea of what to log; centralised sanitisation catches them all.

## Decision

Every log entry passes through a sanitiser before being written. The sanitiser operates as a `structlog` processor installed in the service's logging configuration, so it applies uniformly regardless of which library or which call site produced the entry.

The sanitiser walks the log record recursively. It redacts any value whose key matches a case-insensitive pattern list, and any string that matches a value-level pattern.

### Key-level redaction (field names)

```
password, passwd, secret, api_key, apikey, access_token, refresh_token,
bearer, authorization, x-api-key, cookie, set-cookie, csrf, private_key,
telegram_bot_token, telegram_update_token, signature, otp, pin, card_number,
cvv, session_id, idempotency_key
```

Values of matching keys are replaced with the marker string `"***"`. The marker is specifically three asterisks — short, distinctive, and the string itself is not something a payload is ever expected to contain.

### Value-level redaction (patterns)

Some secrets arrive without a helpful key name: a Stripe secret key embedded in a free-form error message, a Telegram webhook URL containing the bot token as a path segment. The sanitiser runs a small set of high-signal regexes over any string value:

- JWTs: `eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}`
- Generic bearer tokens (40+ chars of base64-like entropy): redacted only when the surrounding context is suggestive
- Stripe key prefixes (`sk_live_`, `sk_test_`): always redacted
- Telegram bot token shape (`[0-9]{8,10}:[A-Za-z0-9_-]{35}`): always redacted

Value-level redaction is deliberately conservative — the key-level list catches most cases, and aggressive value-level patterns risk redacting legitimate data (user-provided API keys inside an error message, for example). The two tiers are complementary.

### Scope

The sanitiser applies to:

- All application logs emitted via `structlog`.
- HTTP request/response logging in FastAPI middleware.
- The interaction log (ADR-0011) payload before it is written to Postgres. A redacted Telegram webhook payload is the only form that ever reaches the `interactions.payload_sanitised` column — the name itself is a reminder.
- The audit log (ADR-0011), on the `before` and `after` snapshot columns.

It does not apply to:

- Stack traces and exception messages emitted by third-party libraries that write directly to stderr, bypassing `structlog`. Those are minimised by pinning dependencies to versions that don't log secrets (verified in `pip-audit`) and by setting library-level log levels conservatively in `logging.config`.

### Testing

Two test patterns enforce the sanitiser:

1. **Unit tests** feed the sanitiser a battery of payloads and assert redaction. Every time a new key name joins the redaction list, a test row joins the battery.
2. **Integration tests** call representative endpoints and assert, by pattern search, that known-secret shapes never appear in captured log output. The test fails loudly if a real token pattern surfaces.

## Consequences

**Easier:**

- A developer who adds `logger.debug("request received", **payload)` in a moment of haste does not leak the password, because the processor has already rewritten the record.
- Incident response after a log exfiltration has a narrow answer: the redacted marker is present where a secret would have been, and the list of what the sanitiser catches is a short file.
- The interaction log and audit log can both carry rich detail — the entire relevant payload — without becoming a treasure trove.

**Harder:**

- The redaction list is a living artefact. A new integration with a new secret shape needs a new entry. PRs that touch `logging_sanitiser.py` are tagged for mandatory review.
- False positives exist. A user whose legitimate form field is named `token` will see it redacted in logs. This is the right bias; when it becomes a debugging problem, we narrow the key name on the sanitiser rather than widen exposure.
- The processor adds a small per-log-entry cost. For our volume this is under a microsecond per record; we measure it rather than assume.

## Alternatives considered

### Rely on convention ("don't log secrets")

The default failure mode for every team that has ever leaked a credential to a log. Rejected.

### Post-hoc redaction at the log storage layer

Loki has pipeline stages that can drop or rewrite labels. Works, but after the fact: the secret was on the network hop from application to Loki. A sanitiser at the source never lets it leave the process.

### Redact at the field declaration level (Pydantic `Field(exclude=True)`)

Good practice and already used on our Pydantic models — `User.password_hash` is excluded from serialisation. But it only covers logs that go through the model; free-form `logger.info("body: %s", raw_body)` sneaks around it. The processor is the catch-all.

### Use a commercial data-loss-prevention product

Overkill at the reference deployment's scale, and the sanitiser above is a well-trodden pattern. A commercial DLP would be the upgrade path if the system ever handled genuinely regulated data.
