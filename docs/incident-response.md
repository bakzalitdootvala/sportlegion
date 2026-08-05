# Incident response

**Language:** English · [Русский](incident-response.ru.md)

> How SportLegion operates during and after an incident. Runbooks live in [runbooks/](runbooks/); post-mortems live in [post-mortems/](post-mortems/); this document is the connective tissue.

## Severity tiers

Severity is defined by **user-visible impact**, not by technical scariness. A silent replication lag that produces no user impact is a SEV3. A 10-minute total outage of booking is a SEV1 regardless of root cause complexity.

| Severity | Definition | Response | Comms |
| --- | --- | --- | --- |
| **SEV1** | Full outage of a core flow (booking, auth, payment). Revenue-blocking. PII disclosure. | Page on-call. IMOC engaged. War room opened. Status page updated within 10 minutes. | Status page + Telegram announce channel |
| **SEV2** | Significant degradation of a core flow, or full outage of a non-core flow (AI assistant, admin panel). Monthly error-budget policy triggers (see [ADR-0032](adr/0032-slo-and-error-budget-policy.md)). | Page on-call. IMOC engaged if duration > 15 min. | Status page updated within 30 min |
| **SEV3** | Minor user-facing impact; workarounds exist; or internal operational concern that does not reach users yet. | Ticket assigned, daytime response. | Internal channel only |
| **SEV4** | Cosmetic or informational. Spelling mistake. One broken link. Flaky test. | Backlog. | None |

Examples for calibration:

- Postgres primary down, Patroni failover in progress (15–30s expected) → SEV2 during the failover window; escalates to SEV1 if it exceeds 2 minutes.
- Shared Redis unreachable → depends on impact: if rate-limit fail-open is accepted per [ADR-0006](adr/0006-fail-open-for-auxiliary-systems.md), SEV3; if FSM state loss affects active user conversations, SEV2.
- OpenAI circuit open, router cascaded to fallback successfully → SEV3 (the system works; degraded mode); SEV2 if fallback also failed.
- Leaked secret in Loki → SEV1 regardless of how minor the secret seems; disclosure policy triggers.

## Roles during an active incident

- **Incident Manager On Call (IMOC).** One person. Owns the overall response, calls SEV level, decides when to escalate, when to open war room, when to close incident. IMOC does not necessarily debug — they coordinate.
- **Technical Lead.** The person closest to the affected subsystem; debugs and executes mitigation. Reports technical status to IMOC.
- **Communications Lead.** One person. Owns external status page, internal stakeholder updates, customer-support messaging. Never the same person as Technical Lead.
- **Scribe.** Takes timestamped notes in the war room. This is the raw material for the post-mortem. A good scribe is the difference between a thorough post-mortem and a guessed-at timeline.

For SEV3 and SEV4, one person can play all roles. For SEV1/SEV2, the roles are split explicitly; IMOC assigns them at war-room opening.

## Communication

### Internal

- **Telegram channel `#sportlegion-ops-incident`** — the primary coordination space during an active incident.
- **Zoom/Google Meet war room** — opened for SEV1 and SEV2 > 15 minutes. Always-on until resolved.
- **Scribe pad** — shared document with running timeline: UTC timestamp, actor, action, observation. Updated continuously, not reconstructed afterwards.

### External

- **Status page** (`status.sportlegion.example`) — updated within the SLA per severity. Plain language, no internal jargon, no component names users don't recognise. "Booking is unavailable in Europe; we are investigating" rather than "Postgres primary in host A experiencing timeout; Patroni quorum unstable".
- **Customer-support template** — a pre-written message the support team can send immediately when users report issues during a known incident. Kept in `docs/incident-templates/` and updated as new recurring-incident shapes are observed.

### Update cadence

SEV1 and SEV2 incidents update the status page **at least every 30 minutes**, even if the update is "still investigating, no change". Silence on a status page during an outage is corrosive to trust.

### Who communicates to whom

- IMOC → internal channel → all-engineering.
- Communications Lead → status page → public.
- Communications Lead → customer support channel → support team.
- No one → Twitter / LinkedIn during an active incident. Post-incident public communication, if any, is composed after the post-mortem exists.

## During the incident

1. **Detect.** Alert fires, human reports issue, synthetic probe fails.
2. **Assess severity.** IMOC applies the table above. Severity can be upgraded as more impact becomes visible; it is rarely downgraded mid-incident.
3. **Open war room** (SEV1/SEV2). Scribe begins timeline.
4. **Identify** the offending component. The [runbooks/](runbooks/) catalogue is the first place to look; a runbook hits means a known incident shape.
5. **Mitigate first, understand second.** Restore service via known good state (rollback, failover, flag flip, cache clear), even if the root cause is not yet clear. Understanding happens in the post-mortem.
6. **Verify** mitigation via the metrics the runbook or SLO burn-rate alert pointed at.
7. **Communicate** resolution on status page and internal channel.
8. **Close** the incident when the affected SLO has stayed within burn-rate thresholds for 30 minutes.

## After the incident

### Post-mortem

Every SEV1 and SEV2 incident produces a post-mortem in [post-mortems/YYYY-MM-{slug}.md](post-mortems/). SEV3 incidents produce a post-mortem if the incident had an unusual shape (novel failure mode, security-adjacent root cause, narrowly-avoided escalation). Template in [post-mortems/](post-mortems/).

The post-mortem is **blameless**. Language like "Alice deployed the change that caused the outage" is wrong; "a deploy of change X caused the outage; the review process that missed the regression is the system that failed" is right. The goal is to understand the system, not to assign fault — fault-finding destroys the candour that makes post-mortems valuable.

Action items from a post-mortem are tagged in a tracker and tracked to completion. A post-mortem whose action items are never done is worse than no post-mortem: the appearance of learning without the reality of change.

### SLO error-budget impact

The incident's contribution to monthly error budget (per [ADR-0032](adr/0032-slo-and-error-budget-policy.md)) is computed and recorded in the post-mortem. If the incident exhausted the monthly budget for a surface, the budget-exhaustion freeze policy applies.

### Timeline preservation

The scribe's raw timeline is preserved in the post-mortem verbatim — not cleaned up. Reading the actual as-it-happened log is often more instructive than the polished narrative.

## Drills

- **Quarterly failover drill** per [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md) — full Patroni failover under load ([ADR-0030](adr/0030-load-testing-methodology.md) scenario 5).
- **Annual runbook rehearsal** — one runbook per quarter is executed in staging by a rotation member who did not write it. A runbook that fails a rehearsal (ambiguous step, missing command, stale link) is immediately revised.
- **Incident-response table-top** twice a year — walk through a hypothetical SEV1 together, identify procedural gaps, update this document.

## When to not follow the process

Rare, explicit. The process is the default because it works under pressure. When it doesn't fit:

- **Truly small, obvious fix that's already rolling out.** A one-line config change that's rolled back in 30 seconds doesn't need a war room. Still gets a line in the ops log.
- **Security incident under active disclosure.** Communications rules change; legal gets involved earlier; public communication is typically deferred. The [SECURITY.md](../SECURITY.md) policy governs here, not this document.
- **Provider-side outage with no mitigation on our side.** Status page update, no war room, watch provider status. Post-mortem still written — our response and our customer communication are what we're learning from.

## Related

- [ADR-0032](adr/0032-slo-and-error-budget-policy.md) — what "out of budget" means formally.
- [ADR-0029](adr/0029-ai-security-posture.md) — security-flavoured incident shapes specific to the AI surface.
- [runbooks/](runbooks/) — concrete step-by-step response guides.
- [post-mortems/](post-mortems/) — artefacts produced after incidents.
- [SECURITY.md](../SECURITY.md) — security-specific disclosure process.
