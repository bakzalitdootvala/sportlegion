# Operational Runbooks

This directory holds runbooks for operating the SportLegion system. Every critical alert in Alertmanager carries a `runbook_url` label pointing into this directory; **a runbook exists before the alert it documents is merged**.

A runbook is a document that a new on-call engineer can execute in the middle of the night without the author present and without reading the rest of the codebase first. That constraint shapes its content: concrete symptoms, concrete commands, concrete verification steps. Narrative and background belong in ADRs and DESIGN.md; what belongs here is "what do I *do* right now".

## Canonical structure

Every runbook follows the same skeleton. Deviation is allowed only when the concrete situation demands it.

1. **Symptom** — what the on-call sees first: alert text verbatim, which Grafana panels spike, which log queries light up. If the symptom could be any of several unrelated problems, name each and point to the discriminating signal.
2. **Impact** — what users experience: which flows fail, which degrade, which are unaffected. This frames the urgency.
3. **First-minute checks** — the 3-5 quick signals that confirm or rule out the hypothesis before any action is taken. A runbook that starts with action instead of diagnosis is a bad runbook.
4. **Mitigation** — step-by-step actions ordered from least invasive to most. Copy-pasteable commands where applicable. Expected output of each command.
5. **Verification** — how to confirm mitigation worked. Specific metric returning to green, specific endpoint returning 200, specific log line stopping.
6. **Escalation** — when to page the author, when to involve a provider, when to declare SEV1 per [incident-response.md](../incident-response.md), when to involve legal (privacy-related incidents).
7. **Post-incident** — artefacts to capture before the page closes: timeline, Grafana screenshots, relevant log excerpts, Jaeger trace IDs. These become the raw material for a post-mortem in [post-mortems/](../post-mortems/).

## Filename and scope conventions

- One file per alert-triggering condition, not one per service. A single service may have several runbooks if it fails in several distinct ways.
- Filename pattern: `{component}-{condition}.md` — for example, `postgres-primary-down.md`, `redis-shared-outage.md`, `openai-circuit-open.md`, `rabbitmq-dlq-filling.md`.
- Cross-references between runbooks are relative links.

## Index (populated as runbooks are authored)

The five runbooks initially targeted by [ROADMAP Phase 20 — Observability, resilience, operations](../ROADMAP.md) are:

- `postgres-primary-down.md` — automated Patroni failover didn't complete, or completed but app hasn't reconnected. See [ADR-0019](../adr/0019-postgres-ha-patroni-etcd.md).
- `redis-shared-outage.md` — shared Redis (FSM state, refresh-token blocklist, distributed rate limit) unavailable. Fail-open contract per [ADR-0006](../adr/0006-fail-open-for-auxiliary-systems.md); verify each consumer actually opened.
- `provider-outage-with-fallback.md` — LLM provider circuit open. Router should cascade to fallback per [ADR-0024](../adr/0024-multi-provider-chat-model-router.md); verify fallback succeeded and cost is bounded.
- `rabbitmq-queue-backlog.md` — consumer lag building on `q.ai_ingestion`, `q.notifications`, or similar. See [ADR-0017](../adr/0017-rabbitmq-event-bus.md).
- `rolling-deploy-rollback.md` — deploy failed health-check on one origin; roll back per the active-active deploy choreography in [ADR-0031](../adr/0031-active-active-application-deployment.md).

Additional runbooks are added when their corresponding alert is added.

## Related

- [ARCHITECTURE.md §Alerting](../ARCHITECTURE.md) — Alertmanager tiering, notification channels.
- [incident-response.md](../incident-response.md) — severity tiers, IMOC role, communication templates.
- [post-mortems/](../post-mortems/) — artefacts produced after significant incidents.
- [adr/0032-slo-and-error-budget-policy.md](../adr/0032-slo-and-error-budget-policy.md) — what "the system is healthy" means formally.
