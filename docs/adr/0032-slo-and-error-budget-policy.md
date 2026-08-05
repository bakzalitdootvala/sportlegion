# 0032. Service-level objectives and error-budget policy

- **Status:** Proposed
- **Date:** 2026-04-16
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-16 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The project documents latency targets in several places — [DESIGN.md §Scaling and resilience](../DESIGN.md) states *"p99 target for `/v1/availability/slots` is under 200 ms at 100 RPS"*; [ADR-0019](0019-postgres-ha-patroni-etcd.md) claims a 15-30s RTO on failover; [ADR-0030](0030-load-testing-methodology.md) translates these into pass criteria for load tests. None of these is an SLO in the operational SRE sense. An SLO is a *budgeted* measurement with a *policy* attached: you state what "healthy" means as a number over a window, and you agree what happens when the system falls short.

Without SLOs plus an error-budget policy, "the system is reliable" is a phrase, not a measurement. Release cadence is governed by taste; deploys continue during incidents because no explicit rule says stop. A reliability claim needs the measurement *and* the policy behind it — not just the latency target.

## Decision

### Per-surface SLOs

Reliability is defined per user-visible surface, not per component. A user cares that "booking works", not that "the database pool is fine". Availability + latency SLOs per surface:

**The per-surface numbers live in [docs/quality-targets.md](../quality-targets.md), which is the single source of truth.** §1 of that document holds the availability targets by tier; §3 holds the latency thresholds at p50/p95/p99/p99.9. This ADR deliberately does **not** restate them.

That is not stylistic. A duplicated SLO table drifts, and the drift is silent: two documents each stating an availability target for the same surface — say 99.0% against 99.9%, the difference between budgeting seven hours of monthly downtime and forty-three minutes — give whoever writes the alert rules no way to tell which is authoritative. A number that appears in two documents has no owner. This ADR owns the *policy*, `quality-targets.md` owns the *numbers*.

What this ADR does own is the arithmetic that turns an availability target into a budget, which is pure function of the target and therefore cannot drift:

| Availability SLO | Monthly error budget (30-day window) |
| --- | --- |
| 99.99% | 4 m 19 s |
| 99.95% | 21 m 36 s |
| 99.9% | 43 m 12 s |
| 99.0% | 7 h 12 m |

`budget = (1 − SLO) × 30 days`. Look up the surface's target in `quality-targets.md` §1, read its budget here.

**How availability is measured.** `1 − (errors / total_requests)` over a rolling 30-day window, with "error" defined below.

**How latency is measured — and why the old definition was impossible.** The latency SLI is *the fraction of successful requests that came in under a stated threshold*; the SLO is that this fraction meets its target over the 30-day window. The threshold and the target fraction must be the **same quantile**:

| Threshold from `quality-targets.md` §3 | Target fraction under it |
| --- | --- |
| p50 | ≥ 50% |
| p95 | ≥ 95% |
| p99 | ≥ 99% |
| p99.9 | ≥ 99.9% |

The previous wording — "an endpoint meets the SLO if ≥ 99.9% of successful requests came back under the p99 number" — was unsatisfiable by construction. A p99 threshold is *defined* as the value 99% of requests fall under; demanding that 99.9% fall under it is demanding that p99.9 be no worse than p99, which holds only for a distribution with no tail at all. Every endpoint would have shown as failing its latency SLO permanently, and the number that was supposed to drive the error-budget policy would have been noise.

The same wording also hardcoded 99.9% across all surfaces while their **availability** targets ranged from 99.0% to 99.99% — coupling the latency fraction to a constant that has nothing to do with it. The fraction now comes from the quantile of the threshold being measured, per row, per the table above.

**Why the AI surface gets the loosest availability target.** External provider latency and availability dominate the AI path, and chasing four-nines on a surface that spends most of its wall-clock inside a third-party model API is magical thinking. The cost control ([ADR-0024](0024-multi-provider-chat-model-router.md)) and the fallback behaviour are the real reliability story for AI; `quality-targets.md` §1 carries the number.

### What counts as an error

- **Counts.** Any 5xx from our application. Client-observed timeouts (p99 threshold exceeded by >2×, or TCP/TLS timeout). Circuit-breaker-closed-but-timed-out states.
- **Does not count.** 4xx client errors. Expected `409 Conflict` on booking collisions (this is correct behaviour under the [ADR-0004](0004-booking-conflict-detection.md) exclusion constraint). `429 Too Many Requests` caused by correctly-applied rate limits. Successful degraded responses from fail-open paths ([ADR-0006](0006-fail-open-for-auxiliary-systems.md)) — these degrade *quality*, not availability.

### How SLIs are measured

Composite of two signal sources:

- **Real-user measurements (RUM)** — 70% weight. Derived from OpenTelemetry span data ([ADR-0018](0018-opentelemetry-collector.md)): every incoming HTTP request is a data point.
- **Synthetic probes** — 30% weight. Probers from three geographic locations every 30 seconds per endpoint. Synthetics catch silent outages during low-traffic hours when RUM alone produces noisy small-sample-size numbers.

Both streams feed Prometheus recording rules (`ops/prometheus/slo_rules.yaml`), which publish `slo:availability:30d{service=...}` and `slo:latency:30d{service=...}` gauges.

### Burn-rate alerts

The tiers are the canonical Google SRE Workbook multi-window multi-burn-rate set, and — like the SLO numbers — they are stated once, in [docs/quality-targets.md §5](../quality-targets.md): **14.4× over 1 h (2% of budget, page)**, **6× over 6 h (5%, page in business hours)**, **1× over 3 days (10%, ticket)**. Each pairs with a short confirmation window so the alert clears on recovery instead of hanging.

Two things were wrong in the version of this table that lived here, and both would have reached production as alert thresholds:

- The lookback column was shifted by one row. It listed 14.4× against a 5-minute lookback and 6× against 1 hour — but in the Workbook pattern those are the *short confirmation* windows; the long windows that trigger are 1 hour and 6 hours respectively. As written, the page would have fired on a five-minute blip.
- A **3×-over-6-hours** tier was invented in place of the canonical **1×-over-3-days**, and its stated consequence, "15% of monthly budget in 24 hours", does not follow from its own numbers: 3 × (24 ÷ 720) is **10%**, not 15%. The invented tier is also the wrong shape — the third canonical tier exists to catch a *slow* burn that the fast tiers miss, which a six-hour window cannot do.

The rules themselves live in `ops/alertmanager/slo_alerts.yaml` and reference runbooks in [docs/runbooks/](../runbooks/).

### Error-budget policy

When a surface's remaining monthly error budget crosses a threshold, behaviour changes:

| Budget consumed | State | Policy |
| --- | --- | --- |
| 0–50% | Green | Normal operations. Deploys continue as usual. |
| 50–90% | Yellow | Reliability-relevant work gains priority in the next sprint. New feature work continues, but PRs touching the affected surface require a reviewer checkbox confirming no reliability regression. |
| 90–100% | Orange | **Feature freeze on the affected surface.** Only bugfixes and reliability improvements merge for that surface until next window. Other surfaces continue normal operations. |
| >100% (over budget) | Red | **Full release freeze on the affected surface.** Incident treated as SEV2+, post-mortem mandatory per [incident-response.md](../incident-response.md). Next deploy requires reliability-review signoff. |

The policy is **per-surface**, not global. If `/v1/ai/ask` busts its budget but `/v1/bookings/*` is green, booking continues shipping. This keeps the incentive local: the team responsible for the affected surface is the team affected by the freeze.

### Artefacts

- `docs/slos/README.md` — the SLO table, monthly historical performance, rolling-window summary.
- `ops/prometheus/slo_rules.yaml` — recording rules for SLI computation.
- `ops/alertmanager/slo_alerts.yaml` — burn-rate alert definitions.
- Grafana dashboard `sportlegion-slos.json` — per-surface SLO status, remaining budget, burn rate histories.

### Review cadence

SLOs and their policy are reviewed quarterly. Criteria for adjustment:

- **Consistent over-achievement** (observed > target + 0.05% for three consecutive months) — either tighten the target (we have headroom) or reduce operational investment (the target is stricter than the business needs).
- **Chronic miss** (observed < target for two consecutive months) — root-cause analysis, then either ratchet investment up or loosen target with rationale.

Changes go through an ADR revision (`Revision history` entry on this ADR), not a silent edit.

## Consequences

**Easier:**

- "How reliable is the system" produces a number per surface, updated continuously.
- Release pace is governed by measured reliability, not by optimism.
- On-call responding to a page knows immediately which surface is out-of-budget and the runbook covers it.
- Feature-vs-reliability debates have a referee: the error budget.

**Harder:**

- Recording rules, synthetic probers, and dashboards are real infrastructure that must be kept alive.
- The freeze policy is unpopular and requires team buy-in; without enforcement it becomes theatre.
- SLOs are a forecast; mis-calibrated SLOs (too tight, too loose) corrode trust fast. First-year calibration is continuous.
- The AI endpoint SLO requires separating "our contribution to failure" from "OpenAI's contribution"; the split isn't always clean.

## Alternatives considered

### No formal SLO — just alerts on specific error rates

Traditional. Catches outages, misses the slow burn that exhausts reliability over a month without tripping any single alert — the failure mode an error budget exists to make visible.

### A single system-wide SLO

Simpler, hides which surface is the problem, discourages per-service ownership of reliability. Per-surface granularity matches the [ADR-0002](0002-service-boundaries.md) service boundaries.

### SLAs (contractual) instead of SLOs (internal)

Appropriate once there are external customers with contracts. Without those contracts there is nothing to attach an SLA to; the SLOs above are the engineering commitment, the SLAs would be a commercial derivative of them.

### Four-nines everything

Not honest for this system. The AI surface depends on external providers; promising 99.99% on `/v1/ai/ask` would be a number pulled from thin air. Different surfaces have different natural ceilings; the table reflects those.
