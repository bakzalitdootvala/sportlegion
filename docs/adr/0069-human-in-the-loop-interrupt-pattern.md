# 0069. Human-in-the-loop via LangGraph `interrupt()` with tiered review queue and reviewer feedback flywheel

- **Status:** Proposed
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Human-in-the-loop (HITL) is the load-bearing safety construct for any AI system operating in a domain with real-world consequences. The agentic-AI ecosystem has converged on three things:

1. **LangGraph's `interrupt()` + checkpointer** has become the canonical primitive for pausing a graph mid-execution, persisting the exact state, surfacing a payload to a human, and resuming with `Command(resume=...)` once the human responds. This is now first-class in LangGraph; pre-2026 implementations using event-bus-only handoff (which is what we have today) lose the graph-level context and cannot deterministically resume.
2. **Tiered SLA** (P0/P1/P2) is the operational shape that scales — undifferentiated review queues miss SLAs as volume grows; tiered routing keeps high-stakes decisions inside their budget while letting low-stakes review run async.
3. **Reviewer feedback flywheel** is the difference between an HITL queue that becomes a permanent bottleneck and one that improves the AI over time. Every `approve` / `modify` / `reject` is a labelled training signal that must feed back into few-shot examples, eval sets, and confidence calibration.

Sport-domain regulatory pressure makes HITL more than a nice-to-have. Tier-3 sports per [ADR-0061](0061-sport-catalog.md) (combat sports concussion clearance, post-surgery return-to-training, equestrian after pregnancy, Olympic weightlifting with injury history) carry medical-adjacent stakes; the practitioner-accountability shift in 2026 medical-AI regulation (FDA premarket review for clinical decision support, US state legislatures prohibiting sole-AI decisions in high-stakes claims, CDC March-2026 agentic-research guidance) places the burden on the operator to demonstrate human oversight at decision points. SportLegion already leans medical-adjacent through [ADR-0028](0028-multi-agent-role-decomposition.md), [ADR-0040](0040-fine-tuning-strategy.md), and [ADR-0054](0054-multi-agent-debate.md); HITL closes that loop.

What we have today (audit):

- **Safety Reviewer Agent** ([ADR-0028](0028-multi-agent-role-decomposition.md)) — AI, not human; emits `blocked` / `handoff` verdicts.
- **`ai_drafts` review queue** ([ADR-0053](0053-ai-integration-patterns.md) §3A) — admin approves drafts before applying.
- **Human-handoff event flow** ([ADR-0053](0053-ai-integration-patterns.md) §4) — `human.handoff.requested` published, admin queue surfaces it.
- **15-minute SLA target** ([ADR-0032](0032-slo-and-error-budget-policy.md)) — single tier, undifferentiated.
- **DebateGraph** ([ADR-0054](0054-multi-agent-debate.md)) — `Verdict.abstain` is an escalation signal but routes to canned fallback, not human.

What we lack:

- **First-class graph-level interrupt with state persistence.** Today's handoff is event-emitted; the graph completes, the operator gets a queue item, and resuming a conversation requires re-running everything from the top. This loses the AI's reasoning context and breaks the audit trail.
- **Tiered SLA framework.** One 15-minute target across all handoffs forces P2 quality-review queue to fight for the same SLA as a Tier-3 contraindication clearance.
- **Specialist reviewer pools.** All handoffs go to a single `operator` role; no separation between safety-sensitive, billing-sensitive, and ops-quality reviewers.
- **Confidence-driven adaptive interrupts.** Self-RAG critic ([ADR-0050](0050-self-rag-critic-loop.md)) inspects retrieval scores; nothing inspects synthesis-side confidence to decide pause-or-proceed.
- **Reviewer feedback flywheel.** Admin approvals on `ai_drafts` are terminal — they don't feed back into few-shot ([ADR-0027](0027-few-shot-examples-as-versioned-files.md)), eval sets ([ADR-0040](0040-fine-tuning-strategy.md)), or confidence calibration.

This ADR establishes HITL as a first-class, named, observable subsystem, integrating the above as a coherent set rather than a spreading of partial mechanisms across other ADRs.

## Decision

### LangGraph `interrupt()` + AsyncPostgresSaver as the HITL primitive

The canonical mechanism for *any* node that needs human review:

```python
from langgraph.types import interrupt, Command
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

class HITLPayload(BaseModel):
    """Structured payload surfaced to the reviewer."""
    review_kind: ReviewKind                    # closed enum, see Tiers below
    tier: Literal["P0", "P1", "P2"]
    sla_seconds: int                           # derived from tier × review_kind
    intent: str                                # from intent_router
    sport_id: str | None
    medical_attention_tier: int | None         # from sport, drives Tier-3 routing
    payload: dict                              # the artefact under review (DraftAnswer / ai_draft / etc.)
    reasoning_summary: str                     # why the graph chose to interrupt
    suggested_actions: list[ReviewerAction]    # approve / modify / reject / escalate
    trace_id: str
    confidence: float                          # 0-1; drives calibration

async def some_safety_critical_node(state: AgentState) -> AgentState:
    if needs_human_review(state):
        decision = interrupt(
            HITLPayload(
                review_kind=ReviewKind.SAFETY_TIER_3,
                tier="P0",
                sla_seconds=900,                       # 15 min
                intent=state["intent"],
                sport_id=state["sport_id"],
                medical_attention_tier=3,
                payload=state["draft_answer"].model_dump(),
                reasoning_summary=state["safety_verdict"].rationale,
                suggested_actions=[
                    ReviewerAction.APPROVE,
                    ReviewerAction.MODIFY,
                    ReviewerAction.REJECT,
                    ReviewerAction.ESCALATE_TO_SPECIALIST,
                ],
                trace_id=state["trace_id"],
                confidence=state["safety_verdict"].confidence,
            )
        )
        # decision is whatever the human returned via Command(resume=...)
        state["reviewer_decision"] = decision
    return state
```

The graph **persists state** in `AsyncPostgresSaver` keyed by `thread_id`. Resumption is `graph.ainvoke(Command(resume=ReviewerDecision(...)), config={"thread_id": tid})`. The graph picks up *exactly* where it paused — no replay-from-top, full audit trail, deterministic.

### Checkpointer table

```sql
CREATE TABLE langgraph_checkpoints (
    thread_id    TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    type         TEXT,
    checkpoint   JSONB NOT NULL,
    metadata     JSONB NOT NULL DEFAULT '{}',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE INDEX ON langgraph_checkpoints (thread_id, created_at DESC);
```

(Schema follows LangGraph's `AsyncPostgresSaver` conventions; we register the migration as part of [ADR-0007](0007-migration-safety-policy.md) discipline.)

### `review_queue` — first-class operational table

The interrupt's `HITLPayload` lands in a queue table that drives the admin Review Queue surface ([ADR-0044](0044-admin-panel-sqladmin-mvp.md) Phase B):

```sql
CREATE TABLE review_queue (
    id                       UUID PRIMARY KEY,                -- UUIDv7
    thread_id                TEXT NOT NULL,                   -- LangGraph thread id; resumption key
    review_kind              TEXT NOT NULL,                   -- closed enum, see below
    tier                     TEXT NOT NULL,                   -- 'P0' | 'P1' | 'P2'
    pool                     TEXT NOT NULL,                   -- 'safety_reviewer_human' | 'billing_reviewer' | 'ops_reviewer'
    intent                   TEXT,
    sport_id                 UUID REFERENCES sport (id),
    medical_attention_tier   SMALLINT,
    payload                  JSONB NOT NULL,                  -- the HITLPayload as serialised above
    confidence               NUMERIC(4,3) NOT NULL,           -- 0.000-1.000
    sla_deadline_at          TIMESTAMPTZ NOT NULL,
    status                   TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'claimed' | 'resolved' | 'escalated' | 'sla_breached' | 'expired'
    claimed_by_user_id       UUID REFERENCES users (id),
    claimed_at               TIMESTAMPTZ,
    resolved_at              TIMESTAMPTZ,
    resolved_by_user_id      UUID REFERENCES users (id),
    reviewer_action          TEXT,                            -- 'approve' | 'modify' | 'reject' | 'escalate'
    reviewer_edits           JSONB,                           -- diff for 'modify' actions
    reviewer_notes           TEXT,
    escalated_from_id        UUID REFERENCES review_queue (id),
    trace_id                 TEXT NOT NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    feeds_few_shot           BOOLEAN NOT NULL DEFAULT false,
    feeds_eval_set           BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX ON review_queue (status, tier, sla_deadline_at)
    WHERE status IN ('pending', 'claimed');
CREATE INDEX ON review_queue (pool, status);
CREATE INDEX ON review_queue (thread_id);
```

### `ReviewKind` — closed enum of what gets reviewed

| Kind | Tier | Pool | Trigger |
| --- | --- | --- | --- |
| `safety_tier_3` | P0 | `safety_reviewer_human` | Tier-3 sport contraindication query (combat / Olympic weightlifting / equestrian / plyometric programs per [ADR-0061](0061-sport-catalog.md)) |
| `clinical_clearance` | P0 | `safety_reviewer_human` | Post-surgery / post-injury return; pregnancy + impact-sport question; cardiovascular contraindication |
| `payment_dispute` | P0 | `billing_reviewer` | Refund > €100; chargeback; subscription mid-cycle dispute |
| `membership_policy_edge_case` | P1 | `billing_reviewer` | Pause-cap exhausted but user requests; minimum-term cancellation override; cross-location upgrade ambiguity |
| `ai_draft_booking_plan` | P1 | `ops_reviewer` | `draft_booking_plan` skill output ([ADR-0052](0052-ai-skills-above-tools.md)) — admin approves before booking creation |
| `low_recovery_high_intensity_override` | P1 | `ops_reviewer` | User books high-intensity class with wearable readiness < 30/100; AI suggests recovery alternative ([ADR-0064](0064-wearables-integration.md)) |
| `class_auto_cancel_proposal` | P1 | `ops_reviewer` | AI suggests trainer cancel low-attendance class 24h before start ([ADR-0066](0066-class-capacity-waitlist-skill-levels.md)) |
| `program_adjustment` | P1 | `safety_reviewer_human` | AI proposes workout-program tweak based on training load / recovery — trainer approves before applying ([ADR-0065](0065-workout-programming-model.md)) |
| `vision_form_check_tier_3` | P1 | `safety_reviewer_human` | Vision-input form-check on Tier-3 exercises (heavy barbell lifts with injury history) |
| `faq_gap_signal` | P2 | `ops_reviewer` | Repeated retrieval failures suggest FAQ gap; admin reviews suggested FAQ candidate before publish |
| `canned_response_candidate` | P2 | `ops_reviewer` | AI-drafted canned response for new intent class; admin reviews quality before activating |
| `eval_set_growth_candidate` | P2 | `ops_reviewer` | Adversarial-flagged interaction proposed for inclusion in eval set ([ADR-0040](0040-fine-tuning-strategy.md)) |

The enum is closed. New `review_kind` requires an ADR amendment so SLA budgets, pool routing, and observability cardinality stay disciplined.

### Tiered SLA matrix

| Tier | SLA | Pool default | Burn-rate alert | Escalation if SLA missed |
| --- | --- | --- | --- | --- |
| **P0** | 15 min | `safety_reviewer_human` (or `billing_reviewer` for payment kinds) | Page on > 50% time elapsed without claim | Page primary; auto-escalate to ops director if 2× SLA exceeded |
| **P1** | 1 hour | `ops_reviewer` (or `billing_reviewer` / `safety_reviewer_human` per kind) | Warning at 75% elapsed | Email + Telegram digest if 2× SLA exceeded |
| **P2** | 4 hours | `ops_reviewer` | None (best-effort) | Item drops to a "stale" bucket after 24h; weekly review |

SLA enforcement: a Celery Beat job (`hitl_sla_monitor`, runs every 60s) inspects `review_queue` for items past `sla_deadline_at`, flips status to `sla_breached`, and emits a Prometheus counter + an alert per the matrix above.

### Specialist reviewer pools

Three pools, mapped via `RoleMembership`:

- **`safety_reviewer_human`** — clinical / medical / sport-safety expertise. Required role for `safety_tier_3`, `clinical_clearance`, `program_adjustment`, `vision_form_check_tier_3`. Members tagged on `RoleMembership.role` with explicit role `SAFETY_REVIEWER`.
- **`billing_reviewer`** — finance / billing / refund authority. Required role for `payment_dispute`, `membership_policy_edge_case`. Role `BILLING_REVIEWER`.
- **`ops_reviewer`** — general operations team. Default for P1/P2 ops-class reviews. Role `OPS_REVIEWER`.

A reviewer may hold multiple pool memberships. The Review Queue UI surfaces only items the current user has permission to claim.

Pool extensibility: a new pool requires an ADR amendment (small; just adds a role + routing rule) so the team-pool inventory stays explicit.

### Confidence-driven adaptive interrupts

Confidence thresholds live in `ops/config/hitl_thresholds.yaml`, **versioned outside the ADR** so calibration loops can tune them without ADR churn:

```yaml
# ops/config/hitl_thresholds.yaml
# Format: per-(intent, sport_medical_attention_tier) confidence threshold below which the graph interrupts.
# Higher threshold = more aggressive HITL routing.
defaults:
  contraindications:
    medical_attention_tier_3: 0.95           # nearly always interrupt for Tier-3
    medical_attention_tier_2: 0.85
    medical_attention_tier_1: 0.70
  session_prep:
    medical_attention_tier_3: 0.90
    medical_attention_tier_2: 0.75
    medical_attention_tier_1: 0.55
  service_info: 0.45                          # only interrupt on very low-confidence
  recovery: 0.50
  pricing: 0.40                               # mostly auto
  small_talk: 0.20
calibration_window_days: 30
calibration_target_review_rate: 0.05          # aim for 5% of total queries to interrupt; auto-tune thresholds
```

The thresholds are not a freeze — a calibration job (Celery Beat, weekly) computes:

- **Effective review rate** per (intent, tier) over the window.
- **Reviewer-decision distribution** — if reviewers approve ≥ 95% with no edits at a given threshold, threshold is too aggressive (reduce it). If reject + modify ≥ 30%, threshold is too lax (raise it).
- Proposed adjustment lands as a draft PR on `hitl_thresholds.yaml`. Human merges (this is HITL on HITL — the calibration *itself* requires review).

### Reviewer feedback flywheel

Every resolved `review_queue` row is a labelled example. The flywheel writes back into three downstream surfaces:

#### 1. Few-shot examples ([ADR-0027](0027-few-shot-examples-as-versioned-files.md))

A reviewer who **`modify`s** a `DraftAnswer` to make it correct produces a (input, gold-answer) pair. If `feeds_few_shot = true` is flagged at resolution time:

- A bot-authored pull request appends the example to `sportlegion_ai/few_shots/{intent}.md` under the reviewer's locale section, per [ADR-0027](0027-few-shot-examples-as-versioned-files.md) — the same mechanism the eval-set path below already uses, so the flywheel has one shape rather than two.
- Pydantic-schema validation runs in CI on that pull request, and again at boot.
- The new example reaches production on the next deploy. That latency is the deliberate price of [ADR-0027](0027-few-shot-examples-as-versioned-files.md): a human approves the change to how the assistant speaks before it speaks that way.

The reviewer sees a checkbox "Add this corrected version to the few-shot library" in the admin Review Queue UI. Default off; reviewer opts in for genuinely high-quality cases. Prevents flywheel pollution from low-effort edits.

#### 2. Eval set ([ADR-0040](0040-fine-tuning-strategy.md))

A reviewer who **`reject`s** with reason `incorrect_factual` or `safety_violation` produces an adversarial example. If `feeds_eval_set = true`:

- Append to `sportlegion_ai/eval/sets/{intent}/regression.jsonl` via a bot-authored PR (no direct mutation of eval files; PR review preserves curation).
- The eval set grows from production-encountered failures.
- Future model upgrades and prompt changes ([ADR-0048](0048-prompt-versioning-and-lifecycle.md)) get gated against this expanding set.

#### 3. Confidence calibration

The weekly calibration job referenced under "Confidence-driven adaptive interrupts" reads the entire `review_queue` outcome history. The metric:

- Predicted confidence vs reviewer-action distribution.
- Goal: at confidence X, P(reviewer-approves-without-edit | confidence ≥ X) should be monotonically increasing.
- If miscalibrated, threshold-tuning PR is proposed.

### Integration points with existing ADRs

- **[ADR-0028](0028-multi-agent-role-decomposition.md) Safety Reviewer**: the `blocked` and `handoff` verdicts on Tier-3 intents now trigger `interrupt()` with `review_kind=safety_tier_3`. Lower-tier `blocked` verdicts (Tier 1/2) still take the canned-fallback path — interrupt only when the stakes justify it.
- **[ADR-0050](0050-self-rag-critic-loop.md) Self-RAG**: the `give_up` verdict on high-stakes intents (per `medical_attention_tier`) now interrupts to a human rather than purely falling back to canned. Pure low-stakes off-topic gives still go canned.
- **[ADR-0053](0053-ai-integration-patterns.md) AI integration patterns**: §4 Human-in-loop is the operational summary; this ADR is the implementation. §3A `ai_drafts` table integrates with `review_queue` — drafts that need approval are staged in `ai_drafts` and tracked by a `review_queue` row keyed on the same payload.
- **[ADR-0054](0054-multi-agent-debate.md) DebateGraph**: the `Verdict.abstain` verdict, when emitted in a Tier-3 enrolment, triggers `interrupt(review_kind=safety_tier_3)` rather than the existing `no_consensus` canned fallback. Enrolment-time configuration determines whether abstain → canned or → human.
- **[ADR-0044](0044-admin-panel-sqladmin-mvp.md) Admin panel**: Phase B custom web-admin gets the Review Queue surface — tier-filtered list, SLA countdown timers, claim/resolve flow, reviewer-pool routing, Langfuse-trace deep-link per item.
- **[ADR-0026](0026-tool-calling-scope-and-injection-defense.md) Tool calling**: write-discipline preserved — reviewers' decisions are state changes only via the resume flow, never via direct DB mutation by the AI.

### Observability

- `hitl_review_queue_depth{tier, pool, status}` — gauge.
- `hitl_review_sla_seconds_remaining{tier, pool}` — gauge per active item.
- `hitl_review_resolved_total{tier, pool, reviewer_action, review_kind}` — counter.
- `hitl_sla_breach_total{tier, pool}` — counter; > 0 fires alerts per the matrix.
- `hitl_review_resolution_seconds{tier, pool}` — histogram of claim-to-resolve duration; surfaces reviewer overload.
- `hitl_interrupt_total{review_kind, intent, confidence_bucket}` — counter; the input side of the calibration loop.
- `hitl_calibration_drift{intent, medical_attention_tier}` — gauge of distance between configured threshold and reviewer-approval-rate-derived ideal threshold; > 0.1 triggers a calibration PR.
- `hitl_few_shot_contributions_total{intent, locale}` — counter.
- `hitl_eval_set_contributions_total{intent}` — counter.
- Each interrupted graph carries `trace_id` correlating Langfuse span / OTel trace / `review_queue` row.

### Failure posture

HITL is **primary** — fail-closed semantics:

- Postgres checkpointer down → graph cannot interrupt → fall through to existing event-bus handoff (degraded mode); alert immediately.
- Reviewer pool empty (no on-call SAFETY_REVIEWER) at P0 trigger → escalate-to-ops-director path immediately, do not silently auto-approve.
- SLA breach at P0 → page; do not auto-resolve.
- `review_queue` table partition / DB outage → halt P0 interrupts (refuse to start the affected node), serve canned fallback to user with disclosure ("a human reviewer will follow up shortly via your messenger") and persist the request to dead-letter for later replay when DB recovers.

The asymmetry: P2 quality-review queue may degrade (lose items, retry later); P0 safety queue must never silently bypass human review.

### What HITL is NOT replacing

- The **AI Safety Reviewer Agent** ([ADR-0028](0028-multi-agent-role-decomposition.md)) stays. AI-side review is faster and handles 95%+ of cases; human review is the escalation tier, not the default.
- The **DebateGraph** ([ADR-0054](0054-multi-agent-debate.md)) stays as an automated multi-stance verification that runs *before* the human is interrupted; abstaining debates escalate to human review with the debate transcript attached as evidence.
- The **canned-response fallback** ([ADR-0016](0016-rag-as-langgraph-stategraph.md)) stays for low-stakes off-topic / abuse / unanswerable queries — interrupting a human for "what's the weather in Mars" is a misuse of the queue.

## Consequences

**Easier:**
- HITL is a coherent, named subsystem with one ADR governing its shape, not pieces scattered across [ADR-0028](0028-multi-agent-role-decomposition.md), [ADR-0044](0044-admin-panel-sqladmin-mvp.md), [ADR-0053](0053-ai-integration-patterns.md), [ADR-0054](0054-multi-agent-debate.md).
- Graph-level state persistence means the human resumes the *exact* AI reasoning context — full audit, deterministic replay, no replay-from-top.
- Tiered SLA gives operations a clean knob: tighten P0, loosen P2; capacity planning is per-tier.
- Reviewer feedback flywheel makes the queue *self-improving* over time rather than a permanent linear-scaling bottleneck.
- Sport-domain regulatory posture lands cleanly on top of established ADRs without retrofit.

**Harder:**
- LangGraph `AsyncPostgresSaver` is one more critical-path Postgres consumer; its operational discipline (migrations, backups, query patterns) must match transactional discipline.
- Specialist reviewer pools require staffing — at the reference deployment's scale one person holds every pool, but the routing model is what scales when there are more.
- Confidence calibration is a long-tailed problem; thresholds will need tuning for months as data accumulates. Mitigated by `hitl_thresholds.yaml` versioning and the calibration-PR pattern.
- Reviewer feedback flywheel adds two write paths (few-shot, eval-set) per resolved review — adds 1-2 DB writes per resolution but well within budget.
- Cross-cutting: HITL touches almost every other AI ADR. Future changes need to consider HITL impact.

## Alternatives considered

### Keep event-bus-only handoff (no LangGraph interrupt)

Simplest. Loses graph-state context — the human has the conversation history but not the AI's reasoning at the interrupt point. Resumption requires re-running the graph from the top. Audit trail is fragmented across event log and conversation log. **Rejected** in favour of LangGraph-native interrupt.

### One-tier SLA across all review kinds (status quo)

Cheap to operate. Fails as volume grows: P0 safety items wait behind P2 FAQ-gap items in a single FIFO. Industry consensus 2026 is per-tier SLA. **Rejected.**

### Single reviewer pool (no specialist routing)

Operationally simple at the reference deployment's scale. Misses the regulatory hedge — a clinical-tier-3 contraindication answered by an ops reviewer is exactly the case 2026 medical-AI guidance is trying to prevent. Routing logic is small; the cost of getting it wrong is large. **Rejected.**

### Vendor HITL platform (Scale AI, Label Studio, Argilla)

Scale AI (per-annotation cost), Label Studio (good for annotation, less so for an operational queue), Argilla (open-source, annotation-first). Humanloop is deliberately absent from this list: the founders were acqui-hired by Anthropic in August 2025 and the standalone platform was **sunset on 8 September 2025** — it is not a purchasable option. All add vendor lock and SaaS cost against our self-hosted posture ([ADR-0022](0022-langchain-langgraph-role-split.md), [ADR-0034](0034-feature-flags-progressive-delivery.md), [ADR-0045](0045-object-storage-minio.md)). At this scale, building on LangGraph + custom admin UI is the right trade. **Rejected** as primary HITL operational platform. **Argilla** (Apache 2.0, HuggingFace-integrated) is reserved for future training-data curation when fine-tuning ([ADR-0040](0040-fine-tuning-strategy.md)) becomes real — that is a separate concern from operational HITL queue, and a separate ADR if/when adopted.

### Static confidence thresholds in code

Faster to ship; impossible to calibrate without code-deploy per tweak. Versioned YAML keeps thresholds tunable on the same cadence as feature flags ([ADR-0034](0034-feature-flags-progressive-delivery.md)). **Rejected.**

### No reviewer feedback flywheel

The cheapest version of HITL. Locks queue volume to a permanent bottleneck — every misclassification stays a misclassification. Industry best-practice 2026 is unanimous on closing the loop. **Rejected.**

### Adopt LangGraph interrupt without `hitl_thresholds.yaml` (hard-code thresholds)

Misses the calibration story. Calibration is the difference between an HITL system that improves over months and one that bleeds reviewer time. **Rejected.**

### Cross-write reviewer decisions into the few-shot packs without opt-in

Risk: low-quality edits ("fixed a typo") pollute the gold-standard library. Reviewer opt-in checkbox keeps curation intentional. **Rejected** in favour of the opt-in flag.
