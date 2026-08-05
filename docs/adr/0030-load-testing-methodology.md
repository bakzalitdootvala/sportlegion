# 0030. Load-testing methodology and pass criteria

- **Status:** Proposed
- **Date:** 2026-04-15
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-15 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[DESIGN.md §Scaling and resilience](../DESIGN.md) states a concrete performance target — *"p99 target for `/v1/availability/slots` is under 200 ms at 100 RPS"* — and [ROADMAP Phase 8](../ROADMAP.md) schedules the load-testing work. What is missing between the target and the schedule is the *methodology*: what exactly is being measured, under what profile of traffic, with what pass/fail threshold, and where the results live as an artefact. Without that, "we load-tested it" becomes a phrase that means different things to different people and cannot be re-run to check.

A mature load-testing practice has five shapes of test, not one. Each answers a different question about the system:

- **"Does it hold the expected traffic?"** — the baseline.
- **"How much can it hold before it breaks?"** — the stress ceiling.
- **"Does it survive a traffic jump?"** — the spike.
- **"Does it survive for a long time?"** — the soak.
- **"Does the failover story actually work under real load?"** — the failover drill.

A single "load test" that addresses only the first question is the most common failure mode — systems that hold baseline beautifully and fall over on a Black Friday spike, or leak memory over a week and restart themselves twice a day.

The specific tool (k6, Locust, Gatling, JMeter, Artillery) is deliberately not fixed by this ADR. Tool choice is an implementation concern and depends on what shape of scripting fits the team writing the tests. The methodology below applies regardless of which tool produces the numbers.

## Decision

### Five scenarios, each with documented purpose, method, and pass criteria

#### 1. Baseline

**Question.** Does the system meet its advertised performance targets under expected production traffic?

**Method.**
- Sustained traffic at the target rate (initially 100 RPS; revised as the system scales).
- 30-minute duration, with a 5-minute linear ramp-up and a 2-minute cool-down.
- Traffic composition mirrors production intent: roughly 60% catalogue reads, 25% availability queries, 10% booking creations, 5% authentication flows. The exact composition lives in the scenario file and is revised as real usage data appears.
- Environment is a production-shaped staging: same instance sizes, same Postgres / Redis / RabbitMQ configuration, same number of app instances, same cache state (pre-warmed).

**Pass criteria.**
- p50 ≤ 100 ms on catalogue reads.
- p99 ≤ 200 ms on `/v1/availability/slots`.
- p99 ≤ 500 ms on `/v1/bookings/*`.
- Error rate ≤ 0.1% (excluding expected `409 Conflict` on booking collisions, which is correct behaviour, not an error).
- No sustained resource saturation: Postgres pool ≤ 80%, Redis CPU ≤ 70%, application CPU ≤ 70% p99.
- Availability cache hit rate above some baseline (initially 80%, calibrated after first run).

#### 2. Stress

**Question.** Where is the current ceiling? What breaks first?

**Method.**
- Linearly ramp RPS from baseline to failure. "Failure" is defined as sustained error rate > 1%, or p99 above 2 seconds on the availability endpoint, or any 5xx that isn't transient.
- No hard pass threshold — the output is a *number*: the observed ceiling on this hardware with this code. That number is a planning input, not a test verdict.
- Document the *symptom* at the ceiling: which component went first (Postgres pool, Redis, app CPU, GC, OpenAI rate limit). This is often the more valuable result than the RPS number itself.

**Pass criteria.**
- The ceiling must be ≥ 3× the current baseline target (otherwise the baseline runs without safety margin).
- The breakage mode must be graceful: circuit breakers open, 503s returned with `Retry-After`, no data corruption, no stuck transactions. A stress run that ends with "the application crashed and had to be manually restarted" fails regardless of the RPS number.

#### 3. Spike

**Question.** Does the system survive a sudden traffic jump without human intervention?

**Method.**
- Steady baseline for 5 minutes.
- Instant step to 5× baseline for 2 minutes.
- Drop back to baseline for 5 minutes.
- Repeat the step-down cycle once.

**Pass criteria.**
- No data loss. Every `CONFIRMED` booking created during the spike still exists after the dust settles; no orphaned `HOLD` rows persist past their TTL.
- Recovery within 60 seconds: p99 returns to within 1.5× baseline p99 within one minute after the spike ends.
- No manual intervention required during or after.
- If circuit breakers opened during the spike, they close without operator action.

#### 4. Soak

**Question.** Does the system survive continuous load for a long time?

**Method.**
- 60% of the observed stress ceiling (from scenario 2), sustained for 6 hours in staging, 24 hours quarterly.
- Representative traffic mix; no artificial uniformity.

**Pass criteria.**
- Memory growth ≤ 10% over the duration on every service (indicating absence of leaks).
- Connection pools stable; no steady climb towards saturation.
- Latencies stable: p99 drift ≤ 20% over the duration.
- Disk usage, object-storage usage, and log-volume growth all proportional to traffic (no accumulation surprises).
- Zero unexpected restarts.

#### 5. Failover

**Question.** Does the Patroni + etcd failover story from [ADR-0019](0019-postgres-ha-patroni-etcd.md) actually meet its 15–30s RTO under real application load? Does [ADR-0031](0031-active-active-application-deployment.md)'s cross-region failover work the same way?

**Method.**
- Start the baseline load test.
- At a fixed point during the steady-state portion, kill the Postgres primary process (or reboot the primary host).
- Continue measuring until the system has stabilised back into steady-state.

**Pass criteria.**
- Measured RTO ≤ the target from [ADR-0019](0019-postgres-ha-patroni-etcd.md) (15–30 seconds for promotion + reconnection).
- No lost `CONFIRMED` bookings. The exclusion constraint continues to hold after promotion (no double bookings).
- Error spike during the failover window is bounded (both in magnitude and in duration).
- Full error recovery within 2 minutes of the primary failure.
- The recovery runbook named in [ADR-0019](0019-postgres-ha-patroni-etcd.md) is executed *by a human following written steps, without the author present*, and completes successfully.

### Tool selection: deferred

The tool that produces these numbers is not fixed by this ADR. Candidates at the time of writing include k6, Locust, Gatling, JMeter, and Artillery, each with their own strengths. Whichever tool is adopted at implementation time must:

- **Produce reproducible load profiles** stored in git (no UI-only scenarios, no manual-click test setups).
- **Emit results in a machine-readable format** that can be compared run-to-run. Either Prometheus-compatible output or a structured report format.
- **Support both HTTP and streaming protocols** — SSE for selected endpoints, Telegram webhook simulation for bot flows.
- **Run in CI** at the baseline level without external infrastructure beyond what the rest of the test suite needs.

The tool decision is written into [ADR-0030 revision history](#) when it is made.

### Where results live

- `docs/load-tests/{scenario}/{YYYY-MM-DD}.md` — one report per run per scenario, including the numbers, the traffic mix, the environment details, and a short retrospective (what was observed, what was unusual, what follow-ups were filed).
- `docs/load-tests/README.md` — index and trend summary. A reader can see "baseline p99 over the last six months" at a glance.
- `ops/load/` — the scenario scripts themselves, tool-specific, versioned alongside the code they exercise.
- A Grafana dashboard (`ops/grafana/load-test-runs.json`) for historical comparison of key numbers across runs.

### When each scenario runs

| Scenario | Frequency | Where |
| --- | --- | --- |
| Baseline | Every merge to `master` | CI, reduced version (e.g., 30 RPS for 5 minutes) |
| Baseline (full) | Before every release to production | Staging |
| Stress | Monthly, and after any change flagged as performance-sensitive | Staging |
| Spike | Quarterly | Staging |
| Soak | Quarterly, and before any planned staging-to-production promotion | Staging |
| Failover | Quarterly, tracked in the on-call rotation runbook | Staging |

### Results are artefacts, not just numbers

Every run writes a short retrospective (*"what was tested, what was observed, what decisions were taken"*). A regression from the last baseline run by more than 10% on any critical metric fails the CI check and blocks merge. The retrospective is what makes a load test useful six months later; the raw numbers without context rot into meaningless noise.

## Consequences

**Easier:**

- "Did we load-test this?" has one answer per scenario per run, not a debate.
- Performance regressions surface in CI, not after deploy.
- Capacity planning becomes a data-driven exercise with a real ceiling number to divide by, not a guess.
- The failover drill keeps the [ADR-0019](0019-postgres-ha-patroni-etcd.md) RTO claim honest — it's tested, not aspirational.
- Every performance claim (200 ms p99 at 100 RPS) is paired with dated evidence, so the claim can be re-checked instead of trusted.

**Harder:**

- Running five scenarios on a quarterly cadence is real operational work. The tooling must be good enough that it does not become dreaded.
- CI-runtime cost goes up with the baseline-in-CI check. Mitigated by keeping the CI variant short; the full baseline runs on staging, not in CI.
- A production-shaped staging environment is not free. The cost is justified by what a failed load test catches before production.
- Flaky external dependencies (payment-provider mocks, LLM providers) can produce false failures. Stubbing them deterministically for load tests is a named task, not an afterthought.

## Alternatives considered

### No load testing (claim-only)

Cheapest option. Least credible. For a system advertising specific latency targets and an HA topology, not testing is a statement that the claims are aspirational.

### One single load test covering everything

"Run the baseline and call it load tested." Misses the entire category of failures that spike/soak/failover are designed to catch — and those are the ones that bite in production.

### Pin the tool (k6 or Locust) in this ADR

Appealing for concreteness, premature for the project state. Tool choice depends on what the implementation team finds ergonomic; writing it into the ADR now constrains a decision that has better information later. The *methodology* is load-bearing; the tool is interchangeable.

### Outsource to a managed load-testing service (Loader, k6 Cloud, BlazeMeter)

Fast to set up, adds an external dependency and a recurring bill, and moves the result history into a vendor account instead of the repository, where scenarios and baselines are version-controlled next to the code they test. A commercial deployment could swap a managed runner in behind the same scenario files; the scenarios are the artefact, not the runner.

### Continuous (always-on) production load testing

Real-user traffic is the ultimate load test. Useful once the system has users; not yet applicable. Synthetic load tests fill the gap until real traffic exists and remain useful afterwards as deterministic baselines.
