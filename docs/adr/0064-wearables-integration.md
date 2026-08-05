# 0064. Wearables integration: Strava, Garmin, WHOOP, Apple Health, Polar

- **Status:** Proposed
- **Date:** 2026-04-25
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-25 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

A serious sport platform without wearables integration leaves a major value lever on the table. Modern athletes track activity on Strava, recovery on WHOOP, full physiology on Garmin, and aggregated data on Apple Health / Google Health Connect. Pulling that data into our system — *with explicit consent and tight privacy boundaries* — unlocks:

- Personalised workout suggestions in the AI assistant ("you've done 3 high-intensity sessions this week, recovery class today is a good fit").
- Trainer-facing dashboards (1:1 trainers see client recovery / readiness on session start).
- Adaptive workout programming ([ADR-0065](0065-workout-programming-model.md)) — coach plans 4 sessions, system reschedules if WHOOP recovery < 30%.
- Honest engagement metrics (did the user actually attend the booking? wearable cross-checks against booking attendance).

This is also the heaviest privacy surface we have. Heart rate, HRV, sleep, location traces (Strava activities can carry GPS routes) are biometric and quasi-medical. Mishandling cascades into compliance posture ([ADR-0021](0021-compliance-posture.md)) and AI security ([ADR-0029](0029-ai-security-posture.md)).

## Decision

### Provider scope at launch

| Provider | Auth | Data shape | Available to launch? |
| --- | --- | --- | --- |
| **Strava** | OAuth 2.0 + webhooks | Activity-focused (workouts, distance, duration, GPS, HR series) | **Yes** — primary for endurance users |
| **Garmin Connect / Garmin Health API** | OAuth + webhooks | Comprehensive: HR, HRV, sleep, stress, body battery, VO2 max, activities | **Yes** — primary for serious athletes |
| **WHOOP** | OAuth 2.0 + REST | Strain, recovery, sleep, HRV — no GPS, no exercise detail | **Yes** — recovery-focused premium segment |
| **Apple HealthKit** | iOS native (no backend API) | Aggregated everything (HR, HRV, sleep, workouts, SpO2, etc.) | **Conditional** — requires native iOS app; out of launch unless we ship one |
| **Google Health Connect** | Android native (replaces deprecated Fit) | Aggregated similar to HealthKit | **Conditional** — requires native Android app |
| **Polar** | OAuth + REST | Similar to Garmin, smaller share | **Yes** — secondary, lower priority |

#### Native-mobile gap (HealthKit + Health Connect)

Apple HealthKit and Google Health Connect are *not* backend-callable. They require a native mobile app on the user's phone reading from the device's local data store and pushing to our backend. Since SportLegion's launch surface is web + Telegram bot ([ADR-0047](0047-telegram-webhook-ingress.md)) + other messengers ([ADR-0057](0057-multi-messenger-ingress.md)) — *no native app* — both are **deferred**. Their integration ADR opens when we ship a mobile app.

This gap matters less than it sounds: most serious users connect *the actual wearable manufacturer's API* (Garmin, WHOOP, Polar) to our system anyway. Apple Health / Health Connect mostly add convenience for casual users.

### Architecture: provider-adapter pattern, similar to messenger adapters

```
sportlegion_ai/wearables/                     # AI is the consumer of wearables data for personalisation
sportlegion_booking/wearables/                # booking is the *owner* — link, fetch, store
├── adapters/
│   ├── base.py                                # WearableAdapter Protocol
│   ├── strava/
│   │   ├── oauth.py
│   │   ├── webhook.py
│   │   └── normalisation.py
│   ├── garmin/
│   ├── whoop/
│   └── polar/
├── ingestion/                                 # async pull / webhook processing
│   ├── pull_scheduled.py
│   ├── webhook_router.py
│   └── normaliser.py
├── domain/
│   ├── wearable_account.py                    # the user's link to a provider
│   ├── activity.py
│   ├── readiness.py
│   └── sleep.py
└── consent/
    ├── policy.py                              # what we ask for, what we don't
    └── purge.py                               # GDPR / DELETE /v1/me cascade
```

Every adapter implements the same Protocol:

```python
class WearableAdapter(Protocol):
    provider: WearableProvider                          # closed enum

    async def authorise_url(self, user_id: str, scopes: list[str]) -> str:
        """Build OAuth authorisation URL with PKCE."""

    async def exchange_code(self, code: str, state: str) -> WearableTokens:
        """Exchange OAuth code for access + refresh tokens."""

    async def refresh_token(self, account: WearableAccount) -> WearableTokens:
        """Refresh tokens before expiry."""

    async def pull_activities(self, account, since: datetime) -> list[Activity]:
        """Idempotent pull. Returns normalised Activity objects."""

    async def handle_webhook(self, request: Request) -> list[NormalisedEvent]:
        """Verify signature; parse provider payload to normalised events."""

    async def revoke(self, account: WearableAccount) -> None:
        """Provider-side revocation; called on user disconnect or DELETE /v1/me."""
```

### `wearable_account` table — the user's link to a provider

```sql
CREATE TABLE wearable_account (
    id                       UUID PRIMARY KEY,                -- UUIDv7
    user_id                  UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    provider                 TEXT NOT NULL,                   -- 'strava' | 'garmin' | 'whoop' | 'polar' | 'apple_health' | 'google_health_connect'
    external_user_id         TEXT NOT NULL,                   -- provider's id for the user
    scopes_granted           TEXT[] NOT NULL,                 -- e.g. ['activity:read', 'profile:read']
    access_token_encrypted   TEXT NOT NULL,                   -- column-level encryption, key managed via ADR-0038
    refresh_token_encrypted  TEXT,                            -- nullable: WHOOP early-2026 had refresh-less tokens
    token_expires_at         TIMESTAMPTZ NOT NULL,
    linked_at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_sync_at             TIMESTAMPTZ,
    last_webhook_at          TIMESTAMPTZ,
    revoked_at               TIMESTAMPTZ,                     -- soft-disable; row stays for audit
    consent_version          TEXT NOT NULL,                   -- which consent text the user accepted
    UNIQUE (provider, external_user_id) WHERE revoked_at IS NULL
);
CREATE INDEX ON wearable_account (user_id, provider);
CREATE INDEX ON wearable_account (token_expires_at) WHERE revoked_at IS NULL;
```

Tokens encrypted at column level with a key managed under [ADR-0038](0038-secrets-rotation-policy.md). Token rotation cadence per provider varies (Strava ~6 hours, Garmin ~60 days, WHOOP ~90 minutes — provider-specific schedules are encoded in adapter config).

### Normalised data tables

Adapters normalise to a small, stable, **provider-agnostic** schema. Provider-native richness is preserved as `raw_provider_data JSONB` for one-shot needs, but day-to-day reads go through normalised columns.

```sql
CREATE TABLE wearable_activity (
    id                 UUID PRIMARY KEY,
    user_id            UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    wearable_account_id UUID NOT NULL REFERENCES wearable_account (id) ON DELETE CASCADE,
    provider           TEXT NOT NULL,
    provider_activity_id TEXT NOT NULL,
    sport_code         TEXT,                                  -- mapped to ADR-0061 sport.code; NULL if unmapped
    raw_sport_label    TEXT,                                  -- provider's label; for unmapped diagnostics
    started_at         TIMESTAMPTZ NOT NULL,
    duration_seconds   INT NOT NULL,
    distance_metres    NUMERIC(12,2),
    avg_heart_rate     SMALLINT,
    max_heart_rate     SMALLINT,
    calories_kcal      INT,
    elevation_gain_metres NUMERIC(10,2),
    has_gps_track      BOOLEAN NOT NULL DEFAULT false,
    raw_provider_data  JSONB,                                 -- everything else, opaque to queries
    ingested_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (provider, provider_activity_id)
);
CREATE INDEX ON wearable_activity (user_id, started_at DESC);

CREATE TABLE wearable_readiness (
    id                 UUID PRIMARY KEY,
    user_id            UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    wearable_account_id UUID NOT NULL REFERENCES wearable_account (id) ON DELETE CASCADE,
    provider           TEXT NOT NULL,
    date               DATE NOT NULL,                         -- one row per provider per day
    readiness_score    SMALLINT,                              -- 0-100, normalised across providers
    hrv_overnight_ms   NUMERIC(6,2),
    rhr_bpm            SMALLINT,                              -- resting heart rate
    sleep_total_minutes INT,
    sleep_deep_minutes  INT,
    sleep_rem_minutes   INT,
    raw_provider_data  JSONB,
    ingested_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (provider, user_id, date)
);
```

`readiness_score` normalisation:

- Garmin Body Battery → 0-100, used directly.
- WHOOP Recovery → 0-100, used directly.
- Polar Nightly Recharge → 1-5, scaled to 20-100.
- Strava: no readiness signal; row absent.

### Pull vs push: webhook-first, scheduled-poll fallback

- **Strava** — webhook subscription model; we register one global webhook URL; Strava pushes activity created/updated events.
- **Garmin** — Health API pushes via webhook; user-scoped subscriptions.
- **WHOOP** — webhook supported; we use it.
- **Polar** — webhook + AccessLink for backfill.

For all providers, a **scheduled pull job** runs every 6 hours per active account as a backstop:

- Catches events missed during webhook outages (provider or our side).
- Idempotent: `INSERT ... ON CONFLICT (provider, provider_activity_id) DO UPDATE` patterns.
- Backfills new connections (last 30 days on first link).

### Privacy and consent

This is the high-stakes section of the ADR.

#### What we ask for at launch (minimum scope)

- Strava: `activity:read` only. No friend network, no segments, no clubs.
- Garmin: activity, heart rate, HRV, sleep, body battery, stress.
- WHOOP: recovery, sleep, strain, HRV.
- Polar: activity, sleep.

We don't request anything we don't actively use. Scope creep blocked at adapter level — requesting more requires an ADR amendment + UI consent re-disclosure.

#### What we don't pull (even if scope grants it)

- **Continuous GPS traces from Strava activities.** We pull activity *summaries* (start, duration, distance, avg HR) but not the polyline/coordinate stream. GPS routes can deanonymise users' homes; we have no use case justifying the risk.
- **Detailed sleep stages from medical-grade devices.** Sleep-aggregate metrics yes; medical-tier sleep stage ECG-derivative data no.
- **Friend graph / social features from Strava.** No use case.

#### Consent flow

- First time a user goes to "Connect a wearable" in profile, they see a one-page disclosure listing: which provider, exactly which data fields, retention, who can see it (you only; trainer only on session-context-opt-in; aggregate analytics opt-in separately).
- Acknowledgment recorded in `users.consent_flags` with `consent_version`.
- A trainer never sees the raw stream. They see a session-context summary ("user reports recovery 65/100 today") only after explicit *per-session* user toggle.

#### Retention

- Activities + readiness retained 24 months by default (ADR-0021 `DELETE /v1/me` purges all).
- Tokens revoked on disconnect; provider-side revocation called within 60 seconds.
- `raw_provider_data` JSONB pruned at 12 months — keeps storage bounded; normalised columns persist.

#### Data subject rights

- `GET /v1/me/wearables` — current connections + scopes.
- `GET /v1/me/export` (ADR-0021) — includes wearable activity + readiness.
- `DELETE /v1/me/wearables/{provider}` — disconnect + provider-side revoke + delete data.
- `DELETE /v1/me` — cascade purges everything; tokens revoked across all providers.

### AI integration

The AI assistant ([ADR-0028](0028-multi-agent-role-decomposition.md)) consumes wearables data via narrowly-scoped read-only tools per [ADR-0026](0026-tool-calling-scope-and-injection-defense.md):

```python
# tools available to Retrieval Agent:
get_user_recent_activities(user_id, days=7) -> list[ActivitySummary]
get_user_readiness_today(user_id) -> ReadinessSummary | None
get_user_sleep_last_night(user_id) -> SleepSummary | None
get_user_training_load_7d(user_id) -> TrainingLoad     # composite metric, see workout programming ADR
```

Tools are read-only ([ADR-0026](0026-tool-calling-scope-and-injection-defense.md)). `user_id` is session-injected, not a tool argument. Output schemas are minimal — the AI sees aggregated numbers, not raw streams.

Use cases at launch:

- **Class recommendation considering recovery**: "you've done 3 high-strain sessions this week and your recovery is 35/100; here's a mobility class at 18:00."
- **Booking confirmation context**: when user books a HIIT class on a low-recovery day, AI surfaces a gentle warning ("recovery is low today — consider a recovery class instead?") *as a draft suggestion*, never auto-cancels.
- **Trainer briefing card** (per-session opt-in): trainer sees "Client Maria — last 3 sessions: tennis (high), strength (medium), strength (medium). Recovery today: 72/100. Sleep: 7h12m."

### Skills

[ADR-0052](0052-ai-skills-above-tools.md) skills enrolling wearables awareness:

- `recommend_class_by_recovery` (new) — group class suggestion considering today's readiness.
- `explain_training_load` (new) — answer "how much have I trained this week?" with structured output.

### Observability

- `wearable_link_total{provider}` — gauge: active accounts per provider.
- `wearable_pull_total{provider, outcome}` — counter: scheduled-pull successes / failures.
- `wearable_webhook_total{provider, event_type, outcome}` — counter.
- `wearable_token_refresh_total{provider, outcome}` — counter; refresh failures fire alerts.
- `wearable_token_expired_active_total{provider}` — gauge; non-zero is a "we lost connection silently" signal.
- `wearable_revoke_total{provider, reason}` — counter; reasons: `user_disconnect`, `account_deletion`, `provider_revoked`.

### Failure posture

Wearables are **auxiliary** ([ADR-0006](0006-fail-open-for-auxiliary-systems.md)):

- Wearables provider down → AI Skills that depend on readiness gracefully degrade ("recovery data unavailable today").
- Token refresh fails → mark account `expired`, prompt user to reconnect; never block bookings.
- Webhook never arrives → scheduled-pull picks it up within 6 hours.

### Vendor lock and migration

We don't lock a user into one provider. Multi-provider support per user (`wearable_account` is `(user_id, provider)` not a unique-per-user constraint). Switching providers means linking the new one + disconnecting the old; no data migration needed (each provider's data persists in its rows).

## Consequences

**Easier:**
- AI assistant gains real personalisation grounding, not just calendar data.
- Trainer-facing tools become genuinely useful, not just attendance tracking.
- Readiness-aware programming ([ADR-0065](0065-workout-programming-model.md)) gets the input it needs.

**Harder:**
- Five (or four, with HealthKit deferred) provider integrations to maintain. Each has its own auth quirks, webhook signatures, rate-limits, deprecation cycles.
- Privacy surface grows substantially. Biometric data handling cascades into [ADR-0021](0021-compliance-posture.md), [ADR-0029](0029-ai-security-posture.md), [ADR-0040](0040-fine-tuning-strategy.md) (PII protection in fine-tuning) — that PII-protection story now has stronger justification.
- Token storage adds a column-level encryption surface ([ADR-0038](0038-secrets-rotation-policy.md)).

## Alternatives considered

### Use a unified API aggregator (Spike API, Terra, Vital)

Saves us from per-provider integration work — one API, normalised schema, handled OAuth flows. Rejected for launch because: (a) adds vendor lock and per-user pricing, (b) data flows through a third-party we don't control, weakening our compliance story, (c) self-hosted ethos established across [ADR-0022](0022-langchain-langgraph-role-split.md), [ADR-0034](0034-feature-flags-progressive-delivery.md), [ADR-0045](0045-object-storage-minio.md). **Rejected.** Re-evaluate if integration-maintenance cost outweighs vendor cost at scale.

### Pull GPS traces from Strava activities

Tempting for "show me my running route" UX. Rejected on privacy grounds: GPS routes near users' homes are deanonymising; storing them places us in a higher compliance bracket. Activity *summaries* (distance, duration, HR) are 95% of the AI value at 5% of the privacy cost. **Rejected for launch.**

### Skip wearables entirely; rely on self-reported workout data

Loses the most differentiating UX feature for a sport platform. Self-reporting is unreliable for cardio metrics and impossible for recovery. **Rejected.**

### Build a native mobile app to access HealthKit / Health Connect

Worth it eventually; out of scope for launch. The launch web + messengers cover ≥ 90% of users without a native app. **Deferred** with explicit dependency: when a native app ships, this ADR gets a follow-up amendment for HealthKit + Health Connect.

### Mirror wearables data into Qdrant for semantic retrieval

Tempting — "find sessions where I felt strong" via natural-language search. Rejected because: biometric PII into RAG corpus violates [ADR-0021](0021-compliance-posture.md) + [ADR-0029](0029-ai-security-posture.md) discipline. Wearables data lives in Postgres only; AI tools query it directly. **Rejected.**
