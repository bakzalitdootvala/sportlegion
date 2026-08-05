# 2026-02-17 — Example post-mortem: OpenAI router cascade (SEED / EXERCISE)

> **This is a seed post-mortem, not a real incident.** It exists to demonstrate the expected shape and candour of a SportLegion post-mortem before the first real one has to be written. No service was actually impacted; no users were actually affected. The scenario is plausible and internally consistent so that the artefact reads as it should when a real incident lands.

- **Severity:** SEV2
- **Date and duration:** 2026-02-17 14:23–15:11 UTC (48 minutes)
- **Detection source:** Prometheus alert `llm_cost_anomaly_total` burn rate 14.4× (1h lookback)
- **IMOC:** Alice (rotation duty)
- **Technical lead:** Bob (AI service)
- **Comms lead:** Carol (on-call support)
- **Scribe:** Dave (non-duty, joined to scribe)
- **Surfaces affected:** `/v1/ai/ask` (AI assistant), degraded only — core booking unaffected
- **Error-budget impact:** 18% of monthly budget for `/v1/ai/ask` consumed (SLO 99.0%, observed 98.3% for the window)

## Summary

At 14:23 UTC on 2026-02-17, a deploy of `sportlegion_ai` (commit `a3f7c21`) shipped a change to the model-routing matrix in `ops/config/model_routing.yaml`. The YAML file had a typo in the `contraindications` intent entry — a missing colon — which the router configuration parser silently treated as "no rule matches this intent" and fell back to the default route, which at the time was `gpt-5.1-2026-02-15` (the most expensive synthesis model in the configured pool).

For 48 minutes every AI query, including the lowest-stakes `service_info` questions, was routed to `gpt-5.1-2026-02-15`. Per-query cost rose approximately 30×. The `llm_cost_anomaly_total` alert fired at the 1-hour burn-rate threshold; mitigation was to revert the YAML change and flush the router-decision cache. Total excess cost: ~$47. No user-visible quality impact (GPT-5.1 answers are at least as good as intent-appropriate models); the incident is a **cost incident**, not a quality incident.

## Timeline

```text
14:22:05 UTC  Deploy of sportlegion_ai a3f7c21 begins (rolling, EU first)
14:23:41 UTC  EU origin passes health check; weight restored
14:24:10 UTC  First user query on new EU routing; routed to gpt-5.1 (should have been gemini-3-flash-001)
14:27:33 UTC  Alert fires: llm_cost_anomaly_total 1h burn rate 14.4x
14:28:02 UTC  Alice ack's page; opens Telegram #sportlegion-ops-incident
14:29:15 UTC  Alice escalates to SEV2 (burn rate severe, active deploy suspect)
14:30:40 UTC  War room opened; Bob joins as TL, Carol as comms, Dave as scribe
14:31:05 UTC  Bob: "last deploy was 14:22, looking at the diff"
14:33:10 UTC  Bob identifies ops/config/model_routing.yaml change as the only runtime-behaviour change in the deploy
14:34:22 UTC  Bob loads the file in editor; spots the missing colon on line 37 of the intent section
14:35:01 UTC  Bob proposes: revert the YAML, do not roll back the image (no code change)
14:35:40 UTC  Alice approves revert; Bob opens PR reverting the YAML only
14:36:30 UTC  PR merged; Argo/deploy pipeline re-rolls config
14:38:55 UTC  Config deployed to EU; router-decision cache still holds stale decisions
14:39:20 UTC  Bob flushes router-decision Redis cache manually
14:39:45 UTC  New queries now route per intended matrix
14:41:00 UTC  Prometheus dashboard shows cost rate returning to baseline
14:45:00 UTC  Asia and US origins reroll (they hadn't deployed a3f7c21 yet — rolling deploy had paused at first-origin verification)
14:50:00 UTC  All three origins on corrected config
15:11:00 UTC  Alert recovered; 30-minute stable window observed; incident closed
```

## Root cause

A YAML parse error in `ops/config/model_routing.yaml` that did not raise a schema-validation error.

Specifically: a missing colon on line 37 meant the `contraindications` intent's routing rule was parsed as a string, not as a dict. The router's config-loader expected a dict per intent and fell back to the default route when parsing silently failed. Default route at the time was `gpt-5.1-2026-02-15`.

The parse error was silent because:

- The YAML file is loaded without schema validation. A Pydantic-schema validation step was present in the pre-commit hook locally, but not in CI (it was commented out three weeks earlier while debugging an unrelated issue and not uncommented).
- The fallback-to-default behaviour was not logged at WARNING level; it was logged at DEBUG, which is below the production log level.

## Contributing factors

- **No integration test of the routing matrix.** Unit tests cover the router's behaviour given a valid matrix; there is no test that confirms "each intent in the matrix resolves to a non-default provider". Such a test would have caught the typo in CI.
- **CostTracker anomaly alert fired 4 minutes after the bad deploy hit production**, which is fast enough to have caught this before meaningful cost was burned. This is the success story of the incident; the gap was that the alert wasn't wired to block the deploy's progression to Asia/US origins automatically. Rolling deploy continued blindly and would have rolled the bad config to all three origins if the human hadn't intervened.
- **The revert was cleaner than expected** because the YAML is a first-class config artefact, not code. This validated [ADR-0024](../adr/0024-multi-provider-chat-model-router.md)'s decision to keep routing in a versioned YAML file rather than compiled-in constants.

## Impact

- **Users affected:** ~3 200 AI queries served on gpt-5.1 during the window. No user-visible degradation (answers were at least equivalent quality).
- **Cost:** ~$47 excess spend vs intended routing (~$1.60 expected, ~$48 actual for the window).
- **Error-budget impact:** 18% of the monthly budget for `/v1/ai/ask` SLO consumed — the SLO is defined on latency and availability, not cost; latency actually *improved* during the window (gpt-5.1 is faster than Gemini Flash for long contexts).
- **Reputational impact:** none. Status page was updated at 14:32 noting "elevated AI response cost, investigating"; no public post-event communication was necessary.

## What went well

- **Cost-anomaly alert fired within 4 minutes of the bad deploy.** [ADR-0024](../adr/0024-multi-provider-chat-model-router.md)'s CostTracker did exactly the thing it was designed for. Without it, the incident would have been discovered by the monthly budget-burn alert, 4+ hours later.
- **Rolling deploy paused after first origin.** The EU-first, observe-second rolling pattern meant only one third of traffic was affected at alert time. The other two origins were spared by the happy accident that the deploy pipeline was still in its verification window — but we should not rely on timing.
- **Config-as-YAML made the revert a two-line PR.** Compared to reverting a Python constant (which would have required a full re-deploy of the image), the YAML revert rolled in 2 minutes.
- **Blameless framing held in the war room.** No one asked who wrote the typo; everyone focused on why the typo survived CI and how to prevent the next one.

## What went less well

- **Silent YAML parse failures.** Config files should fail loudly when they don't match schema. The fact that a typo produced "default route for everything" rather than "refuse to start" is the underlying design flaw.
- **Pre-commit hook that was commented out in CI.** A validation step that runs only in local pre-commit is security theatre; it must run in CI too. Nothing ensured the validation couldn't drift between local and CI.
- **DEBUG-level log on fallback-to-default.** "Fell back to default route because intent rule didn't match" is a production-relevant event. It should be WARNING with a counter.
- **No auto-halt on cost anomaly during active deploy.** A cost-anomaly alert during the deploy window should auto-pause the rolling deploy. Instead a human had to intervene. If the anomaly had happened overnight, Asia and US would have rolled before anyone woke up.

## Action items

| # | Action | Owner | Due | Status |
| --- | --- | --- | --- | --- |
| 1 | Add Pydantic schema validation to `model_routing.yaml` load path; fail-closed on parse error (refuse to start) | Bob | 2026-02-24 | Open |
| 2 | Move Pydantic config validation from local pre-commit to required CI step | Alice | 2026-02-24 | Open |
| 3 | Integration test: "every defined intent resolves to a non-default route in the loaded matrix" | Bob | 2026-02-28 | Open |
| 4 | Router fallback-to-default log level WARNING + counter `model_router_default_fallback_total{intent}` | Bob | 2026-02-24 | Open |
| 5 | Auto-pause rolling deploy when `llm_cost_anomaly_total` fires during deploy window | Carol | 2026-03-10 | Open |
| 6 | Update `model-routing-matrix-changes` runbook to reference this incident | Bob | 2026-02-22 | Open |

Actions 1, 2, and 3 are the structural fixes. Action 4 is the observability fix. Action 5 is the systemic safeguard. Action 6 is the institutional memory.

## Related

- [ADR-0024](../adr/0024-multi-provider-chat-model-router.md) — the routing matrix that had the typo; validated in practice by the cost-anomaly alert working as designed.
- [ADR-0033](../adr/0033-cost-model-methodology.md) — the cost-observability framework that produced the leading alert.
- [ADR-0034](../adr/0034-feature-flags-progressive-delivery.md) — related progressive-delivery practice; auto-pause on anomaly is the pattern action 5 implements.
- [runbooks/rolling-deploy-rollback.md](../runbooks/README.md) — to be updated per action 6 once runbooks are authored.
