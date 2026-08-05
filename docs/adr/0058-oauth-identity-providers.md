# 0058. OAuth identity providers — Google, Yandex, Apple, Telegram Login

- **Status:** Proposed
- **Date:** 2026-04-24
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-24 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0014](0014-auth-jwt-rotation.md) defines our local-credential auth (argon2id passwords + short JWT access + rotating refresh + reuse-detection). That covers users who choose to register with email/password. In practice, on a sport-services consumer app:

- The Russian-speaking diaspora (Berlin / Paris / Rome / LA) expects Yandex / Telegram-Login as primary; few create yet-another-password.
- French / US users expect Google / Apple / Facebook.
- Indian users overwhelmingly expect Google sign-in plus phone-OTP (the latter handled by [ADR-0095](0095-trai-dlt-sms-msg91.md) MSG91 flow, not as an OAuth provider). WhatsApp does not expose a first-party OAuth identity surface — it is a *channel*, covered in [ADR-0094](0094-whatsapp-business-api-bsp.md), not an identity provider.
- iOS users in any market expect Sign in with Apple as a first-class option.

Adding OAuth/OIDC identity providers is therefore a UX baseline for international deployment, not a "nice to have." This ADR fixes the providers, the protocol shapes (each is different), and the identity-linking story so a single human is one `User` regardless of which providers they used to sign in over time.

## Decision

### Supported providers (Phase A)

| Provider | Protocol | Geography | Verified email | Notes |
| --- | --- | --- | --- | --- |
| **Google** | OIDC | Global (primary IN identity layer) | Yes | Standard OIDC; well-documented; Discovery doc supported |
| **Apple** | OIDC (with quirks) | Global, iOS-heavy | Often "private relay" | Sign in with Apple; see Apple-specific section below |
| **Yandex** | OAuth 2.0 (no full OIDC) | RU + CIS | Yes | Yandex.ID; requires Russian-jurisdiction app registration |
| **Telegram Login** | Telegram-specific (HMAC-SHA256-signed payload) | RU + global Telegram users | No (we have telegram_user_id) | Not OAuth/OIDC; bot-paired login widget |

**Phone-OTP is a separate identity flow**, covered by [ADR-0095](0095-trai-dlt-sms-msg91.md) (MSG91 / TRAI DLT for IN, Twilio Verify globally). It is the primary alternative for IN users without a Google account — but it is not an OAuth provider and has its own verification, retry, and fraud-control story.

**Not in Phase A** (revisit on demand): Facebook (separate from Messenger Platform — different OAuth surface), Microsoft, GitHub, VK (Russian; overlaps Yandex coverage).

### Identity model

A `User` is the authoritative identity. Each external identity is a row:

```sql
CREATE TABLE external_identities (
    id              UUID PRIMARY KEY,                -- UUIDv7 per ADR-0020
    user_id         UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    provider        TEXT NOT NULL,                   -- 'google' | 'apple' | 'yandex' | 'telegram_login'
    external_user_id TEXT NOT NULL,                  -- provider's stable user id (Apple `sub`, Google `sub`, etc.)
    email           CITEXT,                          -- the email the provider returned at link time, if any
    email_verified  BOOLEAN NOT NULL DEFAULT false,
    raw_profile     JSONB NOT NULL,                  -- provider-specific profile snapshot at link time
    linked_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at      TIMESTAMPTZ,                     -- soft-delete; user unlinked
    last_login_at   TIMESTAMPTZ,
    UNIQUE (provider, external_user_id) WHERE revoked_at IS NULL
);
```

A user may link multiple identities. First login on a new provider creates a `User` if no link exists; subsequent logins via the same provider find the existing link. The platform-bot side ([ADR-0057](0057-multi-messenger-ingress.md) `external_identities` table for messenger platforms) is conceptually the same shape but separate: one is OAuth-shaped (`provider`, `external_user_id`, OAuth tokens), the other is messenger-platform-shaped. To avoid two near-identical tables that drift apart, we co-locate them with a `provider_kind ∈ {oauth, messenger}` discriminator and shared schema.

Final shape:

```sql
CREATE TABLE external_identities (
    id, user_id, provider, provider_kind, external_user_id, ...
);
CREATE INDEX ON external_identities (user_id, provider_kind);
```

### Account linking and email collision

Two users showing up via different providers with the *same email* is the highest-risk merge case. Policy:

- First-touch: user signs in via Google with email `a@b.c` → User created.
- Same human signs in via Yandex later, also returns `a@b.c`. We do **not** auto-merge.
- Instead: the user is asked, on the Yandex-login flow, "this email matches an existing account; sign in with Google to link, or proceed with a separate account." Linking requires an active session of the original; otherwise the new login creates a separate `User`.

Hostile takeover via "I forgot the original; just create a new one with the same email" is mitigated by:

- Email being part of the User's `email_verified` story (the original `User` has email proven via OAuth `email_verified`); a new user can claim email-only via the same OAuth provider.
- Sensitive operations (booking modification, payment) require provider re-auth if the linked-account session is older than [ADR-0008](0008-timing-and-ttl-constants.md) `STEP_UP_AUTH_TTL`.

### Per-provider specifics

#### Google (OIDC)

Standard. OIDC discovery URL, `email_verified` claim authoritative. We require `email_verified=true` to auto-merge into an existing email-matched account flow; otherwise treat as unverified. Google's `sub` is stable across email changes — we key on `sub`, not on email.

#### Apple (OIDC with quirks)

Sign in with Apple. Two-step server validation: (1) verify the JWT signed by Apple's published JWKS, (2) for client-side flows, call `/auth/token` with the authorisation code to retrieve Apple's `id_token` server-side.

- **Hide-my-email** support: Apple may return a relay address (`xxx@privaterelay.appleid.com`). Treat it as a real email for delivery; never as a uniqueness key (the same `sub` returns the same relay forever, but we key on `sub`).
- **Name returned only on first authorisation.** We persist the name from the first auth payload; subsequent logins do not return it. Adapter handles this asymmetry — after first link, name comes from `User`, not the provider.
- **Apple JWKS rotation.** Cache JWKS for 1 hour; on signature failure, force-refresh once before rejecting.
- Per [ADR-0037](0037-dependency-security-and-sbom.md), the Apple-validation logic is one of the security-sensitive zones — any change requires explicit security review.

#### Yandex (OAuth 2.0, not OIDC)

Yandex.ID issues an opaque access token; we call `https://login.yandex.ru/info` to retrieve the profile (`id`, `default_email`, `is_avatar_empty`, etc.). No standardised `sub` claim — we key on `id`. Email comes verified by Yandex.

- **Russian-jurisdiction app registration**: the OAuth app is registered through Yandex's developer console; the registration carries data-handling commitments specific to RU jurisdiction. Documented in [ADR-0021](0021-compliance-posture.md) consequences.
- **Token format and expiry**: opaque access token, ~1 year default. We retain only what we need for re-auth; users may unlink in our settings, which clears the token but does not revoke on Yandex side (user must do that in Yandex settings — disclosed in UI).

#### Telegram Login Widget

Distinct from OAuth. The Telegram Login widget produces an HMAC-SHA256-signed payload over `(auth_date, first_name, id, last_name, photo_url, username)` using `SHA-256(bot_token)` as the key. Server validates: HMAC matches, `auth_date` within 24 hours, response from a trusted Telegram domain.

- The bot's own `bot_token` is the secret; it must not appear in client-side code.
- `auth_date` window enforced strictly. Replay protection: store the `auth_date` per user; reject if a newer login already happened.
- Provides only `telegram_user_id` (no email). We treat Telegram Login as identity-only; email collection is a separate post-login step if the user wants email-based notifications.

### Token storage

OAuth refresh / long-lived tokens stored encrypted at rest (column-level encryption with a key managed via [ADR-0038](0038-secrets-rotation-policy.md)). We retain refresh tokens only when we plan to re-call the provider on the user's behalf — currently *only* Google (Calendar API potential, deferred). For others, we discard the OAuth tokens after the login exchange and rely on re-auth for sensitive operations.

### Login session bridges

After successful provider auth, the standard [ADR-0014](0014-auth-jwt-rotation.md) JWT pair is issued. The provider session ends; our session takes over. Refresh-token reuse-detection ([ADR-0014](0014-auth-jwt-rotation.md)) applies regardless of the login origin.

For step-up authentication (large refunds, account deletion):

- Local password users: re-enter password.
- OAuth users with no local password: re-auth via provider.
- Telegram Login users: re-auth via the Telegram widget, fresh `auth_date`.

### Account deletion

[ADR-0021](0021-compliance-posture.md) `DELETE /v1/me` cascades delete `external_identities` rows. We do not attempt to revoke tokens on the provider side (different consent model — user controls that on the provider). UI text discloses this clearly: "to also revoke SportLegion's access on Google, visit your Google account settings."

### Configuration

Per-provider config in `ops/config/oauth_providers.yaml`:

```yaml
providers:
  google:
    enabled: true
    client_id_ref: secrets://google_oauth_client_id
    client_secret_ref: secrets://google_oauth_client_secret
    discovery_url: https://accounts.google.com/.well-known/openid-configuration
    scopes: [openid, email, profile]
  apple:
    enabled: true
    client_id_ref: secrets://apple_service_id
    private_key_ref: secrets://apple_signing_key
    team_id_ref: secrets://apple_team_id
    key_id_ref: secrets://apple_signing_key_id
    scopes: [name, email]
  yandex:
    enabled: true
    client_id_ref: secrets://yandex_oauth_client_id
    client_secret_ref: secrets://yandex_oauth_client_secret
    scopes: [login:email, login:info]
  telegram_login:
    enabled: true
    bot_token_ref: secrets://telegram_bot_token       # same bot as ADR-0047
    max_auth_age_seconds: 86400
```

Provider toggles let us disable a provider during incident response without a deploy.

### Rate limiting and abuse

- Per-IP: ≤ 30 OAuth-init requests per minute (shared Redis bucket per [ADR-0031](0031-active-active-application-deployment.md)).
- Per-user (post-callback): ≤ 5 link/unlink operations per hour. Excessive linking is an account-takeover smell.
- Failed callback validation logged with `oauth_callback_failure_total{provider, reason}`; sustained spike triggers alert.

### Observability

- `auth_oauth_init_total{provider}` — counter.
- `auth_oauth_callback_total{provider, outcome}` — outcome ∈ `{success, signature_invalid, code_expired, email_unverified_blocked, link_collision, internal_error}`.
- `auth_oauth_link_total{from_method, to_provider}` — link-flow counter.
- `auth_oauth_unlink_total{provider}` — counter.
- `auth_session_origin_distribution` — gauge of active sessions broken down by login origin (`local | google | apple | yandex | telegram_login | phone_otp`); useful product signal.

## Consequences

**Easier:**
- International users get a one-tap login with the provider they actually use, per region.
- Account linking story is explicit and audited.
- Adding a sixth provider is bounded to a new adapter + a config row.

**Harder:**
- Apple's signing-key rotation and the "name only on first auth" quirk require careful adapter code.
- Each provider has a separate compliance / data-handling story; [ADR-0021](0021-compliance-posture.md) baseline covers it but per-provider review is needed before enabling in a new jurisdiction.
- Token storage (where we keep refresh) widens the secret-rotation surface.
- Hostile-takeover via email collisions requires UX care; "I'll just sign in with the same email on a different provider" cannot silently merge.

## Alternatives considered

### Single OIDC layer that abstracts all providers (e.g., Keycloak / Auth0)

Tempting — one SDK, one redirect, one session. Rejected because:
- Self-hosted Keycloak adds another stateful service to operate at the reference deployment's scale.
- SaaS Auth0/Clerk/Supabase-Auth contradicts the self-hosted posture established across [ADR-0022](0022-langchain-langgraph-role-split.md), [ADR-0034](0034-feature-flags-progressive-delivery.md), [ADR-0045](0045-object-storage-minio.md).
- Telegram Login is not OAuth/OIDC; an abstraction layer that supports it has to special-case it anyway.

We prefer per-provider adapters with a small shared model. **Rejected** as default; revisit if the provider count exceeds ~7 and per-adapter maintenance becomes a measurable burden.

### Skip OAuth, password-only

Acceptable for an internal tool. Untenable for consumer sport services where sign-up friction kills funnels. **Rejected.**

### Accept any email-verified provider as proof of email and auto-merge

Hostile-takeover risk: an attacker who controls a provider account with the victim's email auto-takes over. Industry consensus is no auto-merge across providers; only an authenticated user can explicitly link. **Rejected** in favour of explicit linking with active-session requirement.

### Revoke tokens on provider side at account deletion

Some providers support this (Google has token revoke endpoint), some don't (Telegram Login has none). Inconsistent across providers; user expectations differ. We disclose in UI that account deletion on SportLegion does not revoke provider-side consent and direct them to provider settings. **Rejected** (current decision).
