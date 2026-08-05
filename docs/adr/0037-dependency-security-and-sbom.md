# 0037. Dependency security and SBOM

- **Status:** Proposed
- **Date:** 2026-04-19
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-19 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Modern Python services pull hundreds of transitive dependencies. A single `fastapi` + `sqlalchemy` + `langchain` + `celery` project sits on 200-400 packages counting transitives. Each of them is a potential source of vulnerabilities, license conflicts, and supply-chain compromises. The industry has converged on a set of practices to manage this — dependency scanning, SBOM generation, automated dependency updates, license compliance, provenance. Without them, "what is in the running image, and is any of it known-vulnerable today?" has no answer that can be produced on demand.

Current state of the project on this axis is narrow: `pip-audit` is listed in the `dev` extras ([pyproject.toml](../../pyproject.toml)), `bandit` for static security checks, pre-commit hooks for ruff. None of these is wired into a policy that says "known CVE of severity X blocks merge", "every release publishes an SBOM", or "outdated dependencies get upgraded on a schedule". Without such policy, the tools are theatre.

The OWASP LLM Top 10 ([ADR-0029](0029-ai-security-posture.md)) and the traditional OWASP Top 10 both list supply-chain and known-vulnerable-components threats explicitly. Supply-chain attacks (dependency-confusion, typosquatting, compromised maintainer accounts) have been real, repeated, and successful in 2020-2026. A system standing on 200-400 packages needs a stated posture toward all of them.

## Decision

### Dependency scanning is CI-gated

Two complementary scanners run on every pull request:

- **`pip-audit`** (already in deps) against the resolved `uv.lock`. Reports known CVEs from the PyPI Advisory Database and OSV.
- **`osv-scanner`** (Google's broader scanner) against the lockfile. Extends coverage with additional advisory sources, including GitHub Advisory Database.

Running both is belt-and-braces: each has vulnerability data the other lacks. They run as a required CI step; a non-trivial finding blocks merge.

Severity gating:

- **Critical / High.** Blocks merge. Either upgrade the affected dependency in the PR, or file a time-bounded waiver (see below) in the same PR.
- **Medium.** Blocks merge if the affected dependency is on a reachable code path (audit-scope); warns otherwise (audit-optional).
- **Low / Informational.** Logged; appears on the weekly dependency-security dashboard; does not block merge.

### Waivers are time-bounded and owned

A waiver is an explicit, reviewed exception allowing a CVE-affected dependency to stay in the lockfile temporarily. Waivers live in `ops/security/dependency-waivers.yaml`:

```yaml
- id: CVE-2026-12345
  package: some-package==1.2.3
  reason: "Vulnerability is in an optional module we do not import; upstream fix scheduled for 2026-05-01"
  expires: 2026-06-01
  owner: alice
  verified_not_reachable_by: ops/security/reachability/cve-2026-12345.md
```

A waiver has a `reason`, an `owner`, and an `expires` date. Expired waivers fail CI like any other finding; keeping an old waiver requires a new review and a new expiry. This prevents the zombie-waiver problem where an exception lives forever because no one revisits.

A `verified_not_reachable_by` field is required for Medium+ severities, pointing to a short analysis document showing that the vulnerable code path is not exercised by our code. Guessing is not verification.

### SBOM generation on every release

Every release produces a Software Bill of Materials in **CycloneDX 1.6** format — the version `cyclonedx-py` emits by default; 1.7 exists (ECMA-424 2nd ed.) and we move when the tool's default moves.

The SBOM is generated with **`cyclonedx-py environment`, run against the built image's own virtualenv** — not against `uv.lock`. Two reasons. First, `cyclonedx-py` has no `uv.lock` reader at all: its subcommands are `environment` / `requirements` / `pipenv` / `poetry`, and upstream states plainly that uv's manifest and lockfile are not supported (uv-created *virtualenvs*, however, are). Second and more important, the environment mode describes **what physically shipped**, whereas the lockfile describes what was supposed to ship. Those diverge exactly when it matters — a failed optional install, a platform-specific wheel, a base-image package. The SBOM has one job, and it is answering "what is in the running image", so it is generated from the running image.

The SBOM is:

- Published alongside the Docker image as an OCI artefact (attached via `cosign`).
- Published in the GitHub release's assets for human consumption.
- Archived in `ops/security/sbom-history/` in git for long-term diff analysis.

A release PR that does not produce an SBOM fails the release workflow. This is the most load-bearing piece of the policy: we always know exactly what is in every deployed image.

### Provenance and signing

Container images pushed to GHCR are **signed with `cosign`** using keyless OIDC-based signing through GitHub Actions. The public verification step is documented in `docs/security/verifying-releases.md`.

A deploy pipeline that receives an unsigned image refuses to deploy. This closes the class of attacks where a compromised registry credential publishes a malicious image under our tag.

### Dependency update cadence

- **Renovate** configured with a conservative policy: minor and patch versions are auto-proposed weekly; major versions are flagged but not auto-merged. Every Renovate PR runs the full CI suite including the two dependency scanners.
- **Critical-severity CVE response:** Renovate is configured to open a PR **within 24 hours** of a critical CVE being published against any direct dependency. The PR is merged or waived within 72 hours — this is the only dependency-related commitment with a hard SLA.
- **Dependency review before merge.** Every Renovate PR includes a summary of changed packages with a link to each package's changelog. A human scans for breaking changes that CI didn't catch.

### License compliance

`pip-licenses` runs in CI against the resolved tree. Permitted licenses are listed in `ops/security/licenses.allowlist.yaml`; anything not on the allowlist fails CI.

Current allowlist (initial): MIT, BSD-2-Clause, BSD-3-Clause, Apache-2.0, PSF, MPL-2.0, ISC, LGPL-3.0-or-later (dynamic linking only). Explicitly blocked: GPL-3.0 (copyleft reach too broad for a potential commercial build), SSPL, BSL, CC-BY-NC (non-commercial clause), any unknown license.

A dependency shipping under a blocked license is removed or replaced; no waivers on license grounds.

### Namespace hardening (dependency-confusion defence)

Python's package index is PyPI-by-default. Dependency-confusion attacks target the case where a private-namespace package name happens to exist on PyPI too — the attacker publishes a malicious package with the same name, and a mis-configured resolver picks up the public one.

Our defences:

- The **specific distribution names** we use under `sportlegion_*` are published to PyPI as defensive placeholders (empty packages with a notice pointing here). Stated precisely, because the weaker claim is the honest one: **PyPI has no prefix reservation** — publishing `sportlegion_booking` occupies exactly `sportlegion_booking` and does nothing to stop anyone registering `sportlegion_fake_package`. Occupying our own names is worth doing, but it is not a namespace defence.
- The **actual** defence against dependency confusion is the committed hash-pinned `uv.lock` below: a package the lock does not name, at a hash the lock does not carry, cannot enter a build regardless of what it is called. Prefix squatting is cosmetic next to that.
- Prefix reservation becomes a real option once PyPI ships **PEP 755** (organisation-scoped namespaces). PEP 752 is accepted, but the PyPI-side policy is still draft and scoped to organisation accounts only. Revisit when it deploys.
- `uv` resolves only from PyPI; we have no private package index. If we ever add one, the configuration will pin per-package sources explicitly, not by index-priority order.
- `uv.lock` is committed. Unlike `requirements.txt` with ranges, the lock is content-hash-pinned; a maintainer-account compromise that publishes a new "patch" version cannot land in production without a lock update.

### Typosquatting detection

On the first use of any new dependency, the PR is required to include a line in the PR description confirming the package name was spelled correctly. This is a human-friction defence against typosquatting (a PR adding `reqeusts` instead of `requests`); CI cannot automatically detect this class because the wrong name is still "real" to the resolver.

### Secrets in lockfile

`gitleaks` runs in pre-commit and in CI against the full diff. A secret detected in the lockfile, in a dependency's metadata, or anywhere else in the diff blocks merge. This is a defence against a rare but real class: a compromised package that includes secrets in its `setup.py` or package metadata.

### Artefacts and dashboards

- `ops/security/sbom-history/` — versioned SBOMs per release.
- `ops/security/dependency-waivers.yaml` — active waivers with expiries.
- `ops/security/licenses.allowlist.yaml` — license governance.
- `docs/security/verifying-releases.md` — how to verify a release image signature.
- Grafana dashboard `sportlegion-supply-chain.json` — open CVEs by severity, waiver count and expiry burn-down, dependency-update lag, last SBOM generation.

## Consequences

**Easier:**

- "What is in our production image" has a precise answer per release, archivable and diffable.
- Known CVEs surface at PR time, not at release time.
- A dependency compromise detected in the ecosystem produces a clear action sequence: find affected releases via SBOM, assess impact, patch.
- License compliance is enforced mechanically, not by memory.

**Harder:**

- Renovate PRs are noisy; triage becomes routine work. The workload is predictable and bounded, but real.
- Waivers require discipline — the expiry mechanism prevents zombie waivers only if owners take the expiration seriously.
- SBOM generation adds 1-2 minutes to the release pipeline. Acceptable.
- Typosquatting mitigations are partially human-in-loop; CI cannot catch everything.

## Alternatives considered

### Rely on pip-audit in CI and nothing else

Current baseline, effectively. Fails at coverage (pip-audit's advisory set is narrower than osv-scanner's), at artefact retention (no SBOM), at signing (no image provenance), and at license compliance. Enough to run, not enough to answer "is what we shipped vulnerable today" without manual work.

### Use a commercial SCA tool (Snyk, Mend, Socket)

Strong products, recurring cost, replace the tools above with one vendor. For commercial deployment very reasonable; here the open-source stack keeps the scanning policy and the SBOM artefacts inside our own CI, with no vendor dependency sitting on a merge-blocking gate. The ADR is swap-in compatible with any of them.

### Freeze dependencies entirely (no updates)

Makes the lockfile a time capsule. The security landscape changes weekly; frozen dependencies accumulate known vulnerabilities. Rejected.

### Lock only direct dependencies; let transitives float

Defeats the point of lockfiles. Accept the full pin or abandon pinning.

### Skip SBOM until commercial deployment

Tempting as cost-saving. Fails on the supply-chain-incident response test: when a widely-used package turns out compromised (real 2022, 2023, 2024 examples), the first question is "were we running it". Without an SBOM archive, the answer is "check every release's lockfile manually", which is too slow.
