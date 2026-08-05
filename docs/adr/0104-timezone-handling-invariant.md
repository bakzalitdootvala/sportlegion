# 0104. Timezone handling invariant — UTC storage, regional render

- **Status:** Proposed
- **Date:** 2026-05-12
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-05-12 — Proposed (design pass formalising the timezone-handling rule that emerges from operating across EU + US + IN, including India's half-hour-offset timezone IST).

## Context

Multi-region SaaS with users in EU, US, and IN faces a known class of bugs around timezone handling. The triad introduces specific complications:

- **EU**: UTC+0 to UTC+3, multiple zones, **observes DST** (CET ↔ CEST shifts, etc.) — bi-annual ambiguous-time edge cases
- **US**: UTC-5 to UTC-10, multiple zones, **observes DST** (EST ↔ EDT, PST ↔ PDT) — similar bi-annual issues, plus Arizona quirks
- **IN**: **UTC+05:30 fixed** — half-hour offset, **never observes DST**

The half-hour offset for IST is the distinctive complication. Code that assumes integer-hour offsets silently misbehaves:

- Cron expressions in UTC firing at `:00` of the hour fire at `:30` IST instead of integer-hour for IN users
- BI rollups bucketed by hour misalign for IN users (their "hour 14" maps to UTC's 08:30-09:30, not 09:00-10:00)
- "Round to nearest hour" logic produces `:30` buckets for IST but never for integer-offset zones
- Calendar widgets that show "every hour from 9 AM" suddenly show "every 30 mins from 8:30" for IN — visual confusion

These bugs often go undetected until a real Indian user complains. By then the bad data is in the warehouse.

The platform needs an explicit, written invariant that everyone codes against.

## Decision

**The platform observes a single timezone-handling invariant: store everything in UTC; render in regional/local time at the edge. No exceptions in code; only the rendering layer (web, mobile, email, push-notification body) deals with local time.**

### The invariant

1. **Storage is UTC**. Every timestamp column in every database — Postgres, ClickHouse, Redis (for date-typed values) — is stored as UTC (`timestamptz` in Postgres, `DateTime` with explicit UTC in ClickHouse, ISO 8601 with `Z` suffix in Redis).
2. **Computation is UTC**. All scheduled jobs (cron, Celery beat, Airflow DAG schedules), all interval calculations, all "X happened Y minutes ago" arithmetic operates on UTC.
3. **Wire format is UTC**. All API payloads carry timestamps as ISO 8601 with explicit `Z` suffix or `+00:00`; never naive timestamps; never local time.
4. **Render is local**. Web frontend, mobile apps, email templates, push-notification bodies, SMS, WhatsApp messages render local time using the user's declared timezone (defaulted from region but user-overridable in profile).
5. **Rendering happens once, at the edge**. No intermediate-layer "let me compute the user's local time" — that's the rendering layer's job exclusively.
6. **User declares timezone explicitly** in profile. Region default at signup (IN → `Asia/Kolkata`, US-East → `America/New_York`, etc.); user can change.

### Per-component implementation

#### Postgres

- All timestamp columns: `timestamptz` (TIMESTAMP WITH TIME ZONE)
- `SET timezone = 'UTC'` enforced session-level on all connections (per `psql` settings + driver config)
- Migration policy: any new column with a date/time value uses `timestamptz`; the use of `timestamp without time zone` is a code-review block
- Application reads: ISO 8601 string with `Z` suffix or `+00:00`

#### ClickHouse

- `DateTime('UTC')` and `DateTime64('UTC', 9)` for nanosecond precision
- Distributed-table queries assume UTC for partitioning
- Per-tenant timezone tags carried as separate dimension column for analytical convenience (allows BI dashboards to group by "tenant local hour" if needed) but never for storage

#### Cron / scheduled jobs

- All cron expressions defined in UTC
- Airflow DAGs: `start_date` UTC, schedule expression UTC, `catchup=false` for non-historical workloads
- "Daily at 9am IST" cron = `30 3 * * *` UTC (with comment annotating the IST equivalent)
- Documented in `docs/runbooks/cron-conventions.md`

#### Application code

- Python: `datetime` with `tzinfo=UTC` always; `datetime.now()` is **banned** in favour of `datetime.now(UTC)` (lint rule via Ruff custom rule or stable existing rule)
- Typing: function signatures take `aware_datetime` type (a Pydantic-validated UTC-aware datetime), not naive `datetime`
- Comparisons between datetimes from different sources rely on the UTC-awareness invariant

#### Wire format (HTTP, events, OpenAPI)

- Pydantic models use `datetime` with `tzinfo=UTC` set in validators; serialisation produces ISO 8601 with `Z` suffix
- OpenAPI schemas annotate `format: date-time` (RFC 3339)
- Event envelopes per [ADR-0078](0078-inter-service-event-taxonomy.md) use UTC ISO 8601

#### Frontend / rendering

- Web: detect browser timezone OR use user-declared profile timezone; render via `Intl.DateTimeFormat` with `timeZone` option
- Mobile (iOS/Android): native locale APIs for rendering
- Email / SMS / WhatsApp / push body templates: render via `Jinja2` filters in `sportlegion_notifications` that accept `timezone` parameter

#### Per-tenant default

Each tenant has a default timezone for ops/admin views (e.g. tenant in Mumbai defaults to `Asia/Kolkata`). User-profile timezone overrides for individual user-facing rendering.

#### IST-specific awareness

A specific `docs/runbooks/timezone-gotchas.md` document captures known IST-related pitfalls:

- "Round to hour" produces `:30` buckets when applied to IST display
- Cron "at noon" fires at 06:30 UTC for IST=`12:00`; documenting this in cron annotations prevents confusion
- BI tools sometimes group by integer-hour silently; verify dashboards work correctly for IN tenants
- Timestamp pretty-printers in dev tools may show local time without tz indicator; UTC-suffix display is required

### Testing posture

Test fixtures use a known-fixed UTC time (`2026-05-12T15:30:00Z`). Region-rendering tests parametrise over (UTC time, user_tz) pairs:

```
@pytest.mark.parametrize("user_tz, expected_local", [
    ("UTC", "15:30"),
    ("America/New_York", "11:30"),       # EDT
    ("Europe/Berlin", "17:30"),          # CEST
    ("Asia/Kolkata", "21:00"),           # IST = UTC + 5:30
])
def test_renders_in_user_local(user_tz, expected_local):
    ...
```

Specific IST test cases:
- "Round to next hour" of `21:23 IST` should produce `22:00 IST` (not `:30`)
- DST boundary tests for EU/US (Mar/Nov transitions); none for IST (no DST)
- 23:30 IST → next day 00:00 IST cross-day test

### What's *not* changed by this

- Per-tenant operating hours (gym opens at 06:00, closes at 23:00) — declared in tenant config as local time strings; converted to UTC ranges at booking-validation time
- User-facing "Schedule" widgets — show local time; book in local time; convert to UTC for storage
- Recurring schedules (weekly classes) — declared as local cron strings; stored with explicit timezone metadata; expanded to UTC datetimes at instantiation

## Consequences

**Easier:**

- **Single source of truth for time** — all comparisons, arithmetic, sorting work correctly regardless of regional users
- **Half-hour timezone bugs eliminated** — IST-specific gotchas don't cascade into stored data
- **DST transitions handled cleanly** — EU/US DST shifts are rendering concerns only, never storage concerns
- **Cross-region analytics consistent** — warehouse rollups use a single time axis (UTC); per-region "local time" reports trivially derived
- **Debuggability** — every stored timestamp visible in a dev tool unambiguously identifies its moment

**Harder:**

- **Discipline required** — every developer must internalise "UTC-only in storage and code"; lint rules enforce but only catch obvious cases
- **Rendering complexity at edge** — every user-facing surface must apply the user's timezone; mistakes show up as wrong-time-displays rather than wrong-data
- **Cross-day events feel non-intuitive** — a class scheduled for 23:30 IST stored as UTC 18:00 may surprise a developer reading the database directly; trained habit overcomes this
- **Booking-window validation involves timezone conversion** — operator declares "open 06:00-23:00 local"; booking validation at UTC time has to convert; well-understood pattern but needs explicit code

## Alternatives considered

### Store local time, render local time (pre-converted)

Decision rejected — defeats cross-region analytics, breaks comparison, doubles storage cost, and tangles every query. Standard anti-pattern.

### Store both UTC and local time (denormalised)

Decision rejected — duplication invites drift; one source of truth (UTC) is cleaner.

### Per-tenant database timezone (not UTC)

Decision rejected — same anti-pattern as "store local time"; cross-tenant analytics destroyed.

### Avoid IST tenants to dodge the half-hour issue

Decision rejected — defeats the entire reason for adding India to the deployment matrix.

## See also

- [ADR-0008](0008-timing-and-ttl-constants.md) — timing constants in seconds (timezone-agnostic)
- [ADR-0078](0078-inter-service-event-taxonomy.md) — UTC ISO 8601 in event envelopes
- [ADR-0083](0083-warehouse-star-schema-scd2.md) — UTC + local-time columns convention in warehouse
- [ADR-0087](0087-multi-region-data-residency.md) — region routing complementary to TZ rendering
