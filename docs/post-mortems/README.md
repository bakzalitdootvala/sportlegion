# Post-mortems

> Artefacts produced after SEV1 / SEV2 (and noteworthy SEV3) incidents. The framework for writing them is in [../incident-response.md](../incident-response.md); template is at the bottom of this file.

## Index

- _none yet — the project is pre-production; this directory exists so an incident has a home to land the day it happens_
- An **example seed post-mortem** — a fictional exercise to demonstrate the expected shape and depth of a SportLegion post-mortem — lives at [`2026-02-example-openai-router-cascade.md`](2026-02-example-openai-router-cascade.md). It is clearly marked as a seed/exercise, not a real incident.

## What belongs here

A post-mortem documents:

- What happened (the scribe's timeline, preserved verbatim).
- Why it happened (root cause, contributing factors).
- What we did about it (mitigation, in the order taken).
- What we learned (actions, owned and dated).

A post-mortem is _not_:

- A place to assign blame (see the blameless policy in [incident-response.md](../incident-response.md)).
- A marketing document (no passive-voice hedging, no "the system experienced unexpected behaviour" when the truth is "a bug we wrote took the database down").
- Optional. SEV1 and SEV2 incidents always produce one.

## Template

Copy to `YYYY-MM-{slug}.md` for a new post-mortem. Keep section names identical across files so they can be scanned consistently.

````markdown
# YYYY-MM-DD — Short descriptive title

- **Severity:** SEV1 / SEV2 / SEV3
- **Date and duration:** YYYY-MM-DD HH:MM–HH:MM UTC (duration)
- **Detection source:** alert / user report / synthetic probe / internal
- **IMOC:** name
- **Technical lead:** name
- **Comms lead:** name
- **Scribe:** name
- **Surfaces affected:** list (e.g., /v1/bookings/*, /v1/ai/ask)
- **Error-budget impact:** X% of the monthly budget for surface Y consumed

## Summary

One to three paragraphs: what a reader who only reads this section needs to know. Plain language. Impact first, cause second.

## Timeline

Raw timeline from the scribe, timestamps in UTC. Do not rewrite. If the incident was long, consider folding routine entries ("ack'd page", "joined war room") but keep technical decisions and observations verbatim.

```text
2026-02-17 14:23 UTC — Alert fired: llm_cost_anomaly_total spiking on OpenAI
2026-02-17 14:24 UTC — On-call @alice paged
2026-02-17 14:27 UTC — War room opened; Bob joined as Technical Lead
2026-02-17 14:29 UTC — Observed: router sending 100% of traffic to gpt-5.1-2026-02-15 instead of routed mix
...
```

## Root cause

What actually caused it. Specific. Points to code, config, or procedure — not to a person.

## Contributing factors

Things that didn't cause the incident but made it worse or longer. Monitoring gaps, documentation gaps, recent changes that widened the blast radius.

## Impact

Quantified:

- Requests failed (count, % of total for the affected surface).
- Users affected (count, tier).
- Revenue impact (if applicable).
- Error-budget consumed (per [ADR-0032](../adr/0032-slo-and-error-budget-policy.md)).
- Reputational / communications impact, briefly.

## What went well

Positive things that made the response faster or less painful. Name specifically. This is not padding; it's the other half of learning — understanding what to repeat.

## What went less well

Procedural friction, ambiguous runbook step, unclear ownership. Again, specific and blame-free.

## Action items

Concrete, owned, dated. Tracked in the project issue tracker; linked from here. Actions that do not fit any existing owner are closed as "won't do" with a reason, not left orphaned.

| # | Action | Owner | Due | Status |
| --- | --- | --- | --- | --- |
| 1 | Add Prometheus alert on cost_anomaly_total lookback 5min | Alice | 2026-02-24 | Open |
| 2 | Update ops/config/model_routing.yaml with explicit safeguard | Bob | 2026-02-20 | Done |
| 3 | Rehearse LLM-provider-outage runbook in staging | Carol | 2026-03-15 | Open |

## Related

Links to related ADRs, other post-mortems, runbooks updated as a result.
````

## Anti-patterns to avoid

- **Vague timeline.** "Around 14:30, the system started acting up." Be precise, even if the precise answer is "the first log line we have is 14:27:41".
- **Passive-voice blame shifting.** "Mistakes were made." No: name the decision that turned out wrong, without naming the person as the fault.
- **Action items that are aspirations.** "Consider improving monitoring." Not an action. Owned, dated, verifiable — or it isn't an action.
- **Promising to rewrite everything.** "We will migrate to service-mesh architecture." Scope an action to the specific lesson of this incident, not to an unrelated system change you've wanted to do anyway.
- **Hiding the embarrassment.** Some post-mortems need to say "the cause was a deployed debugging statement that nobody removed". Say it. Redacting the specific cause in the name of "professionalism" makes future incidents more likely.

## Related

- [../incident-response.md](../incident-response.md) — roles, severity definitions, comms rules during the incident itself.
- [../runbooks/](../runbooks/) — the step-by-step guides whose failures or gaps a post-mortem often reveals.
- [../adr/0032-slo-and-error-budget-policy.md](../adr/0032-slo-and-error-budget-policy.md) — error-budget framework that frames "how bad was this incident" numerically.
