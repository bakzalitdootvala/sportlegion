# 0036. API versioning and deprecation policy

- **Status:** Proposed
- **Date:** 2026-04-17
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-17 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0002](0002-service-boundaries.md) treats the REST API as a first-class artefact with an OpenAPI specification that is not an afterthought. [ROADMAP Phase 3](../ROADMAP.md) schedules Schemathesis contract tests in CI. [ARCHITECTURE.md](../ARCHITECTURE.md) assumes a long-running public surface consumed by multiple clients — the bot, a future web frontend, potentially third-party integrations.

What neither ADR-0002 nor any other document states explicitly: **how do we version that API, what constitutes a breaking change, how are deprecations announced, when can a version be retired?** These questions are answered implicitly by "use `/v1/` in URLs", but the implicit answer leaves real decisions unmade and invites drift.

A public API without an explicit versioning policy is a promise the author hasn't read. Once real clients depend on `/v1/bookings/{id}`, changes to that endpoint's response shape or error taxonomy affect them; the policy governs how we do that without breaking faith.

## Decision

### URL-path versioning

The major version lives in the URL path: `/v1/…`, `/v2/…`. This is the most broadly understood convention among API consumers, is cache-friendly at the edge ([ARCHITECTURE.md §Edge and delivery](../ARCHITECTURE.md)), and is trivially visible in logs and dashboards.

Alternatives — `Accept: application/vnd.sportlegion.v2+json`, `X-API-Version` headers, query-string versioning — are rejected. Header-based versioning in particular is poor ergonomics for API consumers (try-it-in-curl becomes harder, CDN cache-keys get murky) and we gain nothing by picking the contrarian option.

### What constitutes a breaking change

A change is **breaking** and therefore requires a new major version if it does any of:

- Removes an endpoint.
- Removes or renames a response field.
- Changes a response field's type.
- Removes a request-accepted field, enum value, or query parameter.
- Narrows an accepted input (a field that was optional becoming required; an accepted value becoming rejected).
- Changes an endpoint's semantics (same shape, different meaning — the most insidious class; the policy is: if a 2024 client and a 2026 client could reasonably observe different outcomes for identical inputs, it's breaking).
- Changes an endpoint's HTTP status code for a given outcome (a 204 that becomes 200 breaks clients checking status code).

A change is **non-breaking** and therefore goes in the same major version if it:

- Adds a new endpoint.
- Adds an optional field to a request.
- Adds a field to a response (clients are expected to tolerate unknown fields per the schema contract).
- Adds a new enum value whose pre-existing fallback behaviour is documented (e.g., a new payment provider code that old clients can safely treat as "unknown provider").
- Relaxes a restriction (a field that was required becoming optional with a sensible default).

### Version lifecycle

Each major version lives in one of three states:

- **Current.** The recommended version. New features land here.
- **Deprecated.** Still works; no new features; a sunset date is announced and on the clock.
- **Sunset.** Removed. Clients receive `410 Gone` with a Problem Details document ([ADR-0002](0002-service-boundaries.md) references RFC 7807 for error shape) linking to the migration guide.

The state of every version is on a dedicated endpoint `GET /meta/versions`, returning a machine-readable document listing every version's state, sunset date, migration guide URL, and the current recommended version. Clients can poll this to detect their own impending obsolescence.

### Deprecation window

A deprecated major version lives **at least 12 months** from announcement to sunset. Longer for widely-adopted versions; 6 months is the minimum for a version that never had external consumers (internal-only use, e.g., a `/v0/` scaffolding version that bot-only talked to).

The 12-month default is calibrated on the observation that integration work in external shops is typically scheduled quarter-by-quarter; a year gives three planning cycles.

### Deprecation signals

From the moment a version is deprecated until the moment it sunsets:

- **`Deprecation` header** on every response (RFC 9745). Value is an HTTP-date of the sunset: `Deprecation: Sun, 06 Feb 2028 00:00:00 GMT`.
- **`Sunset` header** on every response (RFC 8594). Same date.
- **`Link` header** with `rel="deprecation"` pointing to the version's migration guide.
- **`X-SportLegion-Deprecation-Notice`** header with a short plain-text message: `"API v1 is deprecated. Migrate to v2 by 2028-02-06. See <url> for the migration guide."` — not an RFC, just a human-readable hint for developers reading `curl -i` output.

Logs: every request to a deprecated version is logged with `api_version=v1` and counted in Prometheus (`api_request_total{version=v1,status=deprecated}`). Dashboards surface deprecated-version request rate so the team sees how many clients have migrated vs. not.

### Migration guides

Every new major version ships with a migration guide in `docs/api/migration-v1-to-v2.md` (or similar) *before* the previous version is marked deprecated. The guide covers:

- Every breaking change, with before/after examples.
- A deprecation timeline.
- A "translator" section showing, per old endpoint, the equivalent new call pattern.
- Code snippets in the languages clients typically use (Python, TypeScript, at minimum).

A deprecation that ships without a migration guide is rejected in code review.

### Minor / bump identification

Within a major version, additive changes are not called out via a version number (there is no `v1.3` endpoint). Instead, the OpenAPI document carries a `info.version` field incremented with every release containing changes. Clients that need a minor-version-aware contract can read it from `GET /openapi.json`.

Schemathesis contract tests run on every PR against the current OpenAPI; changes that break existing clients surface in CI before merge.

### Error taxonomy

RFC 7807 Problem Details is the error response format across all versions ([ADR-0002](0002-service-boundaries.md) references this already). `type` URIs use the versioned base:

- `https://sportlegion.example/problems/v1/booking-conflict`
- `https://sportlegion.example/problems/v2/booking-conflict` (if the shape of the conflict object changes between versions)

Error taxonomy is versioned alongside the endpoints. A problem type's `type` URI is stable within a version; changing its semantic shape is a breaking change.

### Rate limits and tiers

Rate limits per version per consumer tier are published in `docs/api/rate-limits.md`. Authenticated tiers today: `user` (standard), `admin` (internal). Future third-party tier (when an API key programme exists): `partner`. Changes to rate limits on a live tier are announced via the same deprecation/Sunset header pattern.

### Internal consumers follow the same rules

`sportlegion_bot` and `sportlegion_ai` are external to `sportlegion_booking` per [ADR-0002](0002-service-boundaries.md) — they go through the same versioned endpoints as any other HTTP consumer. This is load-bearing for the policy: dogfooding catches breaking changes before external clients see them. If the internal consumer can't migrate in the same release, the policy's timing applies to it equally.

### Artefacts

- `docs/api/README.md` — human-readable entry point: current version, available versions, how to consume the OpenAPI spec.
- `docs/api/migration-v*-to-v*.md` — one per major-version bump, authored before deprecation of the previous.
- `docs/api/rate-limits.md` — per-tier quotas.
- `/openapi.json` (served by the application) — the machine spec.
- `/meta/versions` (served by the application) — the version-state document.
- Grafana dashboard `api-versions.json` — request rate per version, deprecated-version burn-down trend.

## Schema-first pipeline

Companion to [ADR-0070](0070-inter-service-contracts-openapi.md), which establishes REST + OpenAPI 3.1 + JSON as the sole inter-service contract format. This section pins the *operational* discipline that makes that contract enforceable.

### Source of truth: FastAPI-generated OpenAPI 3.1

`sportlegion_booking` does not maintain a separate OpenAPI document. FastAPI generates `openapi.json` from Pydantic models and route signatures ([ADR-0046](0046-dto-layering-and-mapping.md)). This is the single source of truth — the spec mirrors exactly what the application serves.

Configuration:

- `app = FastAPI(openapi_version="3.1.0", title="SportLegion Booking API", version="v1.0", servers=[...])`.
- `pyproject.toml` pins `fastapi>=0.115` (which emits OpenAPI 3.1 by default).
- Route metadata required: every endpoint declares `tags`, `summary`, `responses` (including error shapes per RFC 7807), and explicit Pydantic models for request and response bodies — no implicit dict-typed payloads.

### CI publishes the spec on every PR

CI step `make export-openapi`:

1. Boots the app in test mode.
2. Calls `/openapi.json`.
3. Writes to `docs/api/openapi-{version}.json` in the repo (committed; reviewable in PR).
4. Validates the spec against OpenAPI 3.1 JSON Schema (catches malformed output).

A separate release pipeline pushes the validated spec as an OCI artefact (same MinIO/registry pattern as the SBOM in [ADR-0037](0037-dependency-security-and-sbom.md)) so external consumers can pin a known-good spec without scraping the live `/openapi.json`.

### Breaking-change detection: `oasdiff` in CI

Every PR that touches API code runs `oasdiff diff` between `master`'s `docs/api/openapi-{version}.json` and the PR's regenerated spec. The tool emits a structured diff classified into:

- **Breaking** — request-side mandatory field added; response-side field removed; status code removed; auth shape changed; content-type narrowed. Per-classification rules match the breaking-change list in §"What counts as a breaking change" above.
- **Non-breaking** — response field added; new endpoint; new optional request parameter; description tweaks.

A PR that introduces a breaking change without bumping the API version (per the URL-path rules above) **fails CI**. Override requires a comment with `# api-break-acknowledged: <reason>` plus a reviewer's explicit approval — same pattern as the dependency-waiver discipline in [ADR-0037](0037-dependency-security-and-sbom.md).

### Cross-service client codegen

`sportlegion_bot` and `sportlegion_ai` do not hand-write DTOs for the booking service's API. Instead, CI runs:

1. After `make export-openapi` produces a fresh spec, run `datamodel-code-generator --input docs/api/openapi-v1.json --output sportlegion_bot/clients/booking/v1/_generated.py --target-python-version 3.12` (and similarly for ai).
2. Generated `_generated.py` is committed under `clients/booking/v{N}/` per service. The hand-written wrapper code (`client.py`) imports from `_generated`, never edits it.
3. CI fails if `git diff` shows uncommitted changes in `_generated.py` — forces the developer to regenerate after API changes.

Naming convention: `clients/booking/v1/_generated.py` for v1, `clients/booking/v2/_generated.py` for v2 (overlap during deprecation per ADR rules). A consuming service depends on a *frozen* generated client per API version it integrates against; upgrading is an explicit code change, not a transparent regeneration.

This eliminates the silent-drift failure mode where bot's understanding of "what `/v1/bookings/{id}` returns" diverges from booking's actual response over multiple PRs. The cost — committed generated code in the repo — is small relative to the failure mode it prevents.

### Web frontend codegen (Phase B)

When the web frontend lands in `sportlegion_web` (separate repo per [ROADMAP](../ROADMAP.md) Beyond-Phase), its CI runs:

```bash
openapi-typescript docs/api/openapi-v1.json --output src/api/_generated.ts
```

The result is end-to-end-typed REST clients on the TypeScript side, materially recovering the developer-experience win that tRPC users get — without adopting tRPC ([ADR-0070](0070-inter-service-contracts-openapi.md) re-evaluation note).

### Contract tests: Schemathesis

`schemathesis run --validate-schema=true docs/api/openapi-v1.json` is part of the CI integration-test suite ([ROADMAP](../ROADMAP.md) Phase 3). Schemathesis generates property-based test cases from the spec — random-but-spec-compliant inputs — and verifies that the live application's responses validate against the declared response schemas.

Failures categorise into:

- **Server-side schema violation** — the implementation diverged from its declared spec; failing test forces either implementation fix or spec update (with breaking-change classification).
- **Hypothesis-found edge case** — Pydantic validation order, locale-edge inputs, etc. — caught before production.

This is the contract-tests layer that makes "spec is the truth" actionable. Without it, the spec drifts from implementation silently.

### Spec-first Postman/Insomnia onboarding

The published OpenAPI 3.1 spec auto-generates Postman / Insomnia collections via `openapi-to-postman` (run on each release). Collections land in `docs/api/postman-collection-v{N}.json`. New consumer onboarding is "import this file".

### Versioning fits the breaking-change rules

The breaking-change classification above is *the* gate for `v1 → v2`. `oasdiff` automation enforces it; human reviewer ratifies. The breaking-change list (request mandatory field added, etc.) is normative — `oasdiff` rules are configured to match.

## Consequences

**Easier:**

- A breaking change has a clear name and a clear procedure; proposing one is a conversation, not a crisis.
- External clients have a year (minimum) of notice, headers they can read programmatically, and a migration guide authored before the announcement.
- Internal consumers share the same treatment — no silent "well, we'll just update the bot" that obscures what an external client would have experienced.
- Request-rate dashboards by version turn "when can we sunset v1" into a data question.

**Harder:**

- Maintaining two major versions simultaneously is real cost — two test suites, two documentation paths, potentially two code paths. The 12-month window bounds but does not eliminate the cost.
- Deciding "is this breaking" is a judgement call on the subtle cases (see the "same shape, different meaning" note above). Expect PRs that surface the question; expect reviewers to have to answer it explicitly.
- Migration guides are real writing. Authored before the deprecation, they become load-bearing artefacts.

## Alternatives considered

### Header-based versioning (`Accept: application/vnd.sportlegion.v2+json`)

Purist-correct per HATEOAS and content negotiation principles. Poor ergonomics for API consumers; try-it-with-curl becomes harder; CDN cache keys muddier. Well-regarded systems (Stripe, GitHub) lean header-based, and we'd be in defensible company either way — path-based is more common and lower-friction, and we're not breaking new ground by picking it.

### Single-version forever ("we never break the API")

Works only if you make no mistakes in initial design. Nobody does. Attempting this produces a sprawl of never-quite-right endpoints that accumulate indefinitely; eventually a client writer has to guess which of three similarly-named endpoints is the intended one. Rejected.

### Date-stamped versioning (e.g., Stripe's `2024-10-28`)

Excellent when the API is changed many times per year and consumers want to pin. Overkill for a project that expects major bumps roughly annually. Revisit if the rate of change ever demands it.

### No version — just update endpoints and tell consumers to update

Disqualifying for any public API. Included here only to name it and move on.
