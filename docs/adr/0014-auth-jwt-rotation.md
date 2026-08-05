# 0014. Authentication via short JWT access + rotating refresh tokens

- **Status:** Proposed
- **Date:** 2026-04-08
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-08 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

SportLegion serves three kinds of clients that must authenticate: the Telegram bot (per-user, long-lived session), a future web frontend (browser-resident session), and administrative tooling (short-lived, scoped). A single authentication story has to cover all three, integrate with multiple social login providers (Telegram Login Widget, Google OIDC, Yandex), and survive reasonable adversary models — token theft, XSS, replay attacks.

The decision points are:

- **Session model:** stateful server sessions (session IDs mapped to rows in Postgres or Redis) versus stateless JWTs?
- **Token lifetime:** short access tokens with refresh, or long-lived opaque tokens?
- **Refresh strategy:** sliding expiry on a single token, or rotating refresh tokens with reuse detection?
- **Password hashing:** which algorithm?

Each has a common-sense answer and a subtly wrong version of the same answer. This ADR picks and motivates each.

## Decision

### JWT access tokens, short-lived

A user authenticates (email+password, OAuth callback, Telegram Login Widget) and receives a JWT access token plus a refresh token. The access token is a signed JWT with a 15-minute lifetime carrying:

```json
{
  "sub": "<user_uuid>",
  "iat": 1713792000,
  "exp": 1713792900,
  "jti": "<random_id>",
  "email": "...",
  "roles": [
    {"loc": "<location_uuid>", "role": "CLIENT"},
    {"loc": "<location_uuid>", "role": "ADMIN"}
  ],
  "home_region": "eu"
}
```

Services verify the token offline using the signing key. No per-request database lookup for authentication — that is the point of JWT over session IDs for a multi-service system.

### Refresh tokens, rotating, with reuse detection

The refresh token is a long random string (not a JWT; nothing is claimed by its bearer except "I have this token"). The server stores `RefreshToken(id, user_id, token_hash, expires_at, revoked_at, user_agent, ip_address)` with `token_hash` a SHA-256 of the token. The token itself lives only in the client.

Refresh flow:

1. Client calls `POST /v1/auth/refresh` with the refresh token.
2. Server looks up the hash in `refresh_tokens`. If missing, unexpired, and not revoked: continue.
3. Server issues a **new pair** — new access, new refresh — and marks the old refresh as `revoked_at = now()`. A pair rotation, not a refresh-in-place.
4. The old refresh must never be usable again.

**Reuse detection.** If the old refresh is presented a second time (it is already revoked): this is a strong signal that the token was stolen and is being replayed. The server revokes *all* of that user's active refresh tokens and emits a security alert. The legitimate user has to re-authenticate, which is a minor inconvenience; the attacker loses access immediately.

Refresh tokens expire after 30 days.

### Storage

- **Web frontend:** access token in JavaScript memory, refresh token in a `Secure; HttpOnly; SameSite=Lax` cookie. The access token is unreachable to XSS-injected JavaScript (it's in the JS heap, not in `localStorage`); the refresh token is unreachable to JavaScript at all (`HttpOnly`). Page reload loses the access token; the client silently calls `POST /v1/auth/refresh` using the cookie and gets a new one.
- **Telegram bot:** both tokens in Redis, keyed by `telegram_user_id`. The bot never shows tokens to the user. On a 401 response from the booking service, the bot attempts a refresh; if that fails, it falls back to a fresh Telegram login.
- **Admin tooling:** access token only, entered interactively per session. No refresh tokens for CLI.

### Password hashing

`argon2id` via `argon2-cffi`. Not bcrypt. argon2id won the Password Hashing Competition, is memory-hard (resists GPU attacks), and is the modern default. Cost parameters are tunable per deployment and currently set to 64 MB memory, 3 iterations, 1-lane parallelism.

The hash column is `VARCHAR(128)`; the full argon2 output including parameters, salt, and hash fits comfortably. Upgrading parameters later is transparent — argon2 encodes its parameters in the hash, and we re-hash on successful login if the user's stored hash uses older parameters.

### OAuth providers

One `OAuthIdentity(id, user_id, provider, provider_sub, linked_at)` row per (provider, user) pair. Providers: Google (OIDC), Yandex (OIDC-adjacent), Telegram Login Widget. `authlib` handles the heavy parts; we wrap it with a uniform `oauth_callback(provider, code)` that either creates a new User-plus-Identity or matches an existing User by `provider_sub` and extends the session.

Linking multiple providers to one account is supported. A user may have Google + Yandex + Telegram identities on the same `users.id`.

### RBAC

Role is carried in the JWT `roles` claim. A request handler uses a FastAPI dependency:

```python
async def require_role(role: RoleName, location_id: UUID | None = None):
    def dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.has_role(role, location_id):
            raise HTTPException(status_code=403, detail=...)
        return user
    return dependency
```

Roles in the JWT are a snapshot; a role change (admin promoted, demoted, removed) takes effect at the next access-token refresh — within 15 minutes — not immediately. For emergency revocation, the user's refresh tokens are revoked server-side, forcing re-authentication within the 15-minute access-token window.

## Consequences

**Easier:**

- Stateless authentication across three services. `sportlegion_bot` and `sportlegion_ai` do not need to query `sportlegion_booking` for every authentication check.
- A stolen refresh token reveals itself on first replay — the attack window is one refresh, not the full 30-day lifetime.
- Page reloads on the web frontend are transparent: a refresh cookie plus a 15-minute window means the user never sees the login screen from a reload.
- The XSS blast radius is bounded. An `alert(1)` injection cannot steal the refresh token.

**Harder:**

- Access tokens up to 15 minutes stale. An urgent privilege revocation is not instant; it is a forced refresh token revocation followed by the natural access-token expiry. This is acceptable for the system's risk profile and is documented.
- Rotating refresh tokens complicate parallel request handling. If two concurrent tabs both try to refresh, one wins and the other sees its refresh revoked on its next attempt, triggering the reuse-detection alarm. The web client serialises refresh attempts through a single-flight lock.
- The client must distinguish "access expired, refresh succeeds" from "refresh expired, must reauthenticate". The flow is a small state machine, implemented once in the client library.

## Alternatives considered

### Server-stored sessions

Simpler mental model: a session id cookie, a row in a `sessions` table. Every authenticated request hits that table. Works beautifully for a single service; produces one centralised authentication bottleneck for multiple services. Rejected for multi-service deploys.

### Sliding-expiry refresh (single token, extend on each use)

Simpler than rotation; loses reuse detection. A stolen refresh token remains valid for as long as it is used, with no signal of theft. Rotation buys that signal for a small implementation cost.

### Long-lived JWTs without refresh

Done in many hobby projects. The access token is the refresh token in practice. One leak, and the attacker has a month-long bearer. Rejected as a false simplification.

### bcrypt for password hashing

Still acceptable, no longer the modern default. argon2id is the recommendation from the PHC, OWASP, and most cryptographic guidance published in the last few years. No reason to pick the weaker-by-design option.
