# Contributing

**Language:** English · [Русский](CONTRIBUTING.ru.md)

Thanks for taking the time to read this. SportLegion is engineered with the discipline of a shared codebase — the workflow below is part of that discipline.

## Project philosophy

- Small, reviewable changes. Prefer many focused PRs over one large one.
- Architectural decisions are recorded. Non-trivial design choices live in `docs/adr/`, not buried in commit messages.
- Tests are part of the change, not a follow-up.
- The `master` branch is always deployable.

## Development environment

### Prerequisites

- Python 3.12
- [uv](https://docs.astral.sh/uv/) for project dependency management (lockfile, virtualenvs, `uv run`)
- [pipx](https://pipx.pypa.io/) for installing global Python CLI tools in isolated environments
- Docker and Docker Compose

### Tooling policy

This project commits to **uv** and **pipx** as its only Python dependency tooling.

- Project dependencies are installed via `uv sync --all-extras --dev`. Never `pip install -r requirements.txt`, never `poetry`, never `conda`.
- Project commands are invoked through `uv run` (e.g., `uv run pytest`, `uv run ruff check`). This guarantees every contributor runs the same pinned versions.
- Adding a dependency: `uv add --optional <service> <pkg>` for a service's runtime deps, or `uv add --optional dev <pkg>` for tooling. Plain `uv add` writes to `[project.dependencies]`, which is deliberately empty — the base package has no runtime deps of its own.
- Tools that are used globally on your machine but are not part of any specific project (for example an ad-hoc `httpie` or a shared `commitizen`) are installed via `pipx install <tool>`.

Mixing tools (pip, poetry, rye, conda) inside this repository is explicitly out of scope; CI will assume a uv-based workflow.

### First-time setup

```bash
make install     # uv sync --all-extras --dev, then installs the pre-commit hooks
make check       # lint + typecheck + unit tests — run this before every PR
```

`make help` lists every target. The build system is complete, but many targets are **phase-gated**: while the implementation they drive has not landed, they print `TODO (ROADMAP Phase N)` and exit non-zero rather than pretending to succeed. `make up` (the Docker stack) is one of these today. Targets that work now: `install`, `lint`, `format`, `typecheck`, `test`, `test-unit`, `check`, `coverage`.

Coverage has an 80% branch-coverage gate, enforced by `make coverage` and by CI — deliberately *not* by `make test`, so that a bare test run stays green while implementation phases are still landing.

## Commit conventions

All commits follow [Conventional Commits](https://www.conventionalcommits.org/):

```text
<type>(<scope>): <subject>

[optional body]

[optional footer]
```

Allowed types: `feat`, `fix`, `chore`, `docs`, `test`, `refactor`, `perf`, `ci`, `build`, `revert`.

Typical scopes: `booking`, `bot`, `ai`, `domain`, `auth`, `availability`, `infra`, `adr`, `deps`.

Examples:

- `feat(domain): add Location model with country, locale, and currency`
- `fix(availability): correct tstzrange boundary handling at DST transition`
- `docs(adr): record pluggable payment provider decision`
- `chore(deps): bump sqlalchemy to 2.0.36`

Commit messages are validated by a `commitizen` pre-commit hook (added in a later PR).

## Branches

- `master` — always green, always deployable to production.
- `dev` — integration branch; continuous deployment to the staging environment.
- Feature branches: `feat/<short-name>`, `fix/<short-name>`, `refactor/<short-name>`, etc. Branched from `dev`, merged back into `dev` via pull request.

## Pull requests

- Keep PRs focused: ideally under 400 changed lines excluding generated files.
- Describe *why* the change exists. Link the relevant ADR if an architectural decision is involved.
- Ensure CI is green before requesting review.
- Self-review your PR first. Leaving comments on your own code where the reasoning is non-obvious is encouraged.

## Architecture Decision Records

When you find yourself making a design choice that future-you would want to understand, write an ADR. See `docs/adr/0001-record-architecture-decisions.md` for the format and rationale.

## Documentation languages

This repository maintains **bilingual** user-facing documentation: English (primary) and Russian. Engineering artifacts stay single-language (English).

### Bilingual files

| File | English | Russian |
| --- | --- | --- |
| README | `README.md` | `README.ru.md` |
| CONTRIBUTING | `CONTRIBUTING.md` | `CONTRIBUTING.ru.md` |
| SECURITY | `SECURITY.md` | `SECURITY.ru.md` |
| Architecture | `docs/ARCHITECTURE.md` | `docs/ARCHITECTURE.ru.md` |
| Design | `docs/DESIGN.md` | `docs/DESIGN.ru.md` |
| Roadmap | `docs/ROADMAP.md` | `docs/ROADMAP.ru.md` |
| Technology stack | `docs/stack.md` | `docs/stack.ru.md` |
| Per-host inventory | `docs/per-host-inventory.md` | `docs/per-host-inventory.ru.md` |
| Quality targets | `docs/quality-targets.md` | `docs/quality-targets.ru.md` |
| i18n reference | `docs/i18n.md` | `docs/i18n.ru.md` |
| Cost model | `docs/cost-model.md` | `docs/cost-model.ru.md` |
| Incident response | `docs/incident-response.md` | `docs/incident-response.ru.md` |

**Parity is structural, not just linguistic.** The Russian file is a full counterpart, not a summary: same headings in the same order, same tables with the same rows, same depth of explanation. A change to one side is incomplete until the other side carries it.

The table above is the enforcement surface, so it has to list every pair. An undeclared pair has no contract, and nothing catches it drifting. Adding a bilingual document means adding its row here in the same change.

A quick check before opening a PR that touched documentation:

```bash
# Compares heading LEVELS in sequence, so it catches reordering as well as
# a missing section. Fenced code blocks are stripped first — a `# comment`
# inside a Python example is not a heading, and counting it produces
# false failures on every document that contains one.
headings() { awk '/^```/{f=!f; next} !f && /^#{1,6} /{sub(/ .*/,""); print}' "$1"; }
for ru in $(git ls-files '*.ru.md'); do
  en="${ru%.ru.md}.md"
  diff <(headings "$en") <(headings "$ru") >/dev/null \
    || echo "heading structure differs: $en vs $ru"
done
```

### English-only

- Code, docstrings, inline comments.
- Commit messages (Conventional Commits convention).
- ADRs in `docs/adr/`.
- CHANGELOG (auto-generated from commit messages).
- OpenAPI specification and API error messages.
- `.env.example` and configuration comments.

### Synchronization rules

1. **Any change to a bilingual file must update both language versions in the same PR.** A CI check verifies that the number of markdown headings matches between paired files.
2. Heading hierarchy (H1 → H3) stays identical across versions.
3. New bilingual documents are created in both languages in the same commit.
4. If a section cannot be meaningfully translated (for example, a grammar example), mark it with `<!-- i18n-skip: reason -->` on the line before the section.

### Language switcher

Every bilingual file starts with a switcher on its second line:

- English: `**Language:** English · [Русский](FILE.ru.md)`
- Russian: `**Язык:** [English](FILE.md) · Русский`

## Testing standards

- Unit tests for every service-layer function and pure helper.
- Integration tests for database constraints, state machine transitions, and external integrations. Use `testcontainers` to spin up real Postgres and Redis instances rather than mocks.
- End-to-end tests for critical flows (register → book → confirm → cancel).
- Contract tests (Schemathesis) on the OpenAPI spec ensure the implementation does not drift from the published contract.
- Property-based tests (Hypothesis) on availability slot calculation and timezone conversion.
- Use `pytest` markers: `@pytest.mark.unit`, `@pytest.mark.integration`, `@pytest.mark.e2e`, `@pytest.mark.slow`.
- Target coverage: 80% branch coverage, enforced in CI.

## Engineering checklist for a non-trivial PR

Before requesting review on a PR that touches more than a single file or a single unit test, confirm the following. Items marked with † are load-bearing for the project's design philosophy — a PR that skips them invites a reviewer push-back.

### Code

- [ ] Types are strict. No `# type: ignore` without an explanatory comment; `Any` is avoided in public signatures.
- [ ] Public functions have concise docstrings describing *what* and *why*, not *how*.
- [ ] No commented-out code; no TODO without an issue number.
- [ ] Imports sorted by `ruff`.

### Observability †

- [ ] Every new external call (HTTP, DB, cache, queue) produces a log entry with `event="..."` and `trace_id` (structured logging is set up for this automatically; verify the log appears).
- [ ] Business-meaningful operations (booking created, payment succeeded, AI query answered) are wrapped in a manual OpenTelemetry span with domain attributes.
- [ ] Prometheus counters and histograms are added for metrics that a Grafana panel would want to show.
- [ ] A new Grafana panel is added to the relevant dashboard in `ops/grafana/` for any new metric.

### Reliability †

- [ ] External calls have an explicit `timeout`. No use of library defaults.
- [ ] Calls to auxiliary systems (Redis, OpenAI, Qdrant) have an explicit fallback branch per [ADR-0006](docs/adr/0006-fail-open-for-auxiliary-systems.md).
- [ ] Calls to payment providers, OpenAI, or Qdrant are inside a `pybreaker` circuit breaker.
- [ ] Retries on transient failures use `tenacity` with exponential backoff; retries on non-transient failures are explicitly *not* added.
- [ ] POST endpoints with payment side effects accept an `Idempotency-Key` header per [ADR-0005](docs/adr/0005-idempotency-via-sha256-keys.md).

### Security †

- [ ] No secret values in source. `.env.example` has placeholders (`change-me`), real values live only in GitHub Secrets or local `.env` (which is gitignored).
- [ ] New input is validated by a Pydantic model.
- [ ] Authenticated endpoints check roles via the `require_role` dependency, not by reading `request.state.user` directly.
- [ ] Any new logged field is considered against [ADR-0012](docs/adr/0012-log-payload-sanitisation.md); sensitive keys go into the sanitiser's redaction list.

### Data

- [ ] Alembic migrations are idempotent and reversible per [ADR-0007](docs/adr/0007-migration-safety-policy.md). The PR description states the lock class of each DDL operation.
- [ ] New columns have a documented purpose and a retention consideration.
- [ ] Breaking schema changes follow expand-contract across at least two releases.

### Testing †

- [ ] Unit tests for every new pure function.
- [ ] Integration tests for any new exclusion constraint, uniqueness constraint, or multi-row invariant.
- [ ] The PR does not reduce overall coverage below the 80% branch threshold.

### Documentation

- [ ] A non-trivial architectural decision gets its own ADR. The ADR index in `docs/adr/README.md` is updated in the same PR.
- [ ] Any change that affects DESIGN.md or ARCHITECTURE.md updates both the English and Russian versions.
- [ ] Any change that affects a public API endpoint updates the OpenAPI spec (automatic via FastAPI if the Pydantic models are correct; verify the resulting spec diff).
- [ ] CHANGELOG is updated if the change is user-observable. Conventional Commit messages produce the automatic entry; adding a `BREAKING CHANGE:` footer is the right place to draw human attention.

### Ops

- [ ] Any new alert has a runbook in `docs/runbooks/`.
- [ ] Any new configuration key has an entry in `.env.example` and a default in the service's `Settings`.
- [ ] Timing constants added to a service are added to the canonical table in [ADR-0008](docs/adr/0008-timing-and-ttl-constants.md).

## Further reading

- [Roadmap](docs/ROADMAP.md) — the forward-looking plan for the project.
- [Architecture](docs/ARCHITECTURE.md) — runtime components and communication.
- [Design](docs/DESIGN.md) — domain model, invariants, data flows.
- [ADR index](docs/adr/) — every architectural decision, with context and consequences.
