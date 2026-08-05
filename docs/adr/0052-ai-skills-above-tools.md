# 0052. AI skills: composable capabilities above tools

- **Status:** Proposed
- **Date:** 2026-04-23
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-23 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

[ADR-0026](0026-tool-calling-scope-and-injection-defense.md) defines **tools** as narrow, read-only, idempotent units: `lookup_service`, `availability_check`, `lookup_master`, `location_details`. A tool is an atomic wrapper around one external-resource call with strict input validation, output size caps, and session-injected identity.

User-facing capabilities rarely match a single tool. "Find me the nearest available slot for a women's workout on Friday evening" is not one tool call — it's a sequence of lookups, a reasoning step about "nearest," a filter by availability, a ranking by time, and a structured response. Gluing this together inline in the Synthesis Agent prompt is the usual failure mode: prompts grow, logic hides in natural language, testability evaporates.

Anthropic (and later the broader LLM tooling ecosystem) landed on the term **skills** for the next layer up: a composable capability that orchestrates multiple tools and/or prompts behind a typed input/output contract, evaluated as a unit.

[ADR-0028](0028-multi-agent-role-decomposition.md) gives us agents (Retrieval / Synthesis / Safety). [ADR-0016](0016-rag-as-langgraph-stategraph.md) gives us a StateGraph. This ADR defines the third layer: skills sit **inside** the Synthesis Agent (and occasionally other agents), each one a named subgraph with its own contract.

## Decision

### Skill = named LangGraph subgraph with typed I/O

A skill is:

- A named module under `sportlegion_ai/skills/{skill_name}/`.
- A `StateGraph` (subgraph) that plugs into the parent graph via a single entry node.
- A Pydantic `SkillInput` and `SkillOutput` schema (structured I/O per [ADR-0025](0025-structured-output-default.md)).
- A declared list of `required_tools` (subset of tools registered per [ADR-0026](0026-tool-calling-scope-and-injection-defense.md)), validated at boot against the tool registry.
- A declared list of `required_prompts` (names + versions) per [ADR-0048](0048-prompt-versioning-and-lifecycle.md).
- Its own eval set (minimum 20 labelled cases at launch, target 50+) under `sportlegion_ai/eval/skills/{skill_name}/` — evaluated as a unit per [ADR-0040](0040-fine-tuning-strategy.md).

A skill is **not**:

- A single tool call (that's a tool).
- A whole agent (agents are the retrieval/synthesis/safety roles from [ADR-0028](0028-multi-agent-role-decomposition.md)).
- An ad-hoc chain wired up inline in a prompt.

### Skill contract shape

```python
# sportlegion_ai/skills/find_next_available_slot/skill.py

class FindNextAvailableSlotInput(BaseModel):
    user_id: str
    location_id: str | None          # None = "infer from user profile"
    service_id: str
    preferred_window: DateTimeRange | None
    locale: str

class FindNextAvailableSlotOutput(BaseModel):
    slots: list[Slot]                # top-3 candidates, soonest first
    inferred_location_id: str        # if input was None, record what we chose
    alternatives_considered: int     # observability aid

class FindNextAvailableSlot(Skill):
    name = "find_next_available_slot"
    version = "1.0.0"
    required_tools = ["lookup_master_schedule", "availability_check", "lookup_location"]
    required_prompts = [("nodes/slot_ranker", "1.0.0")]

    def graph(self) -> StateGraph: ...
```

### Launch skill set

The first skills to ship map to concrete user-facing capabilities, with the write-path discipline from [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) preserved:

| Skill | Reads | Writes | Notes |
| --- | --- | --- | --- |
| `answer_faq` | FAQ corpus via RAG | — | Baseline skill; wraps the standard RAG flow with an FAQ-specific intent filter |
| `lookup_availability` | trainer schedule + bookings | — | Produces a list of open slots for a trainer/service |
| `find_next_available_slot` | same as above + location inference | — | Adds ranking + "nearest" inference on top of `lookup_availability` |
| `explain_service_with_safety` | service catalogue + contraindications corpus | — | Composed with Safety Agent pass; returns explanation + disclaimers |
| `recommend_trainer` | trainer profiles + user preference features | — | Personalised ranking; no write |
| `draft_booking_plan` | all of the above | — (produces a *draft* only) | Returns a structured booking proposal the user confirms via UI; **never** creates the booking |
| `handoff_to_human` | — | Publishes `human.handoff.requested` event | Escalation only; no AI-generated messages after handoff |

**Not shipped in the initial set** (write-path, explicitly deferred):

- `create_booking`, `cancel_booking`, `reschedule_booking` — these are write operations. [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) reserves writes for confirmed user actions via booking-service UI, not AI-driven flows. Revisit with additional guardrails (confirmation UX, explicit consent token, rate limits per user) in a later ADR.

### Dispatch

`intent_router` (the answer flow of [ADR-0016](0016-rag-as-langgraph-stategraph.md)) emits `IntentClassification` that now includes a `skill_name` field. The parent StateGraph has a dispatch edge: `intent_router` → `<skill_subgraph>` by name. Skills share the parent `RunState` envelope (user_id, locale, trace_id, etc.) but each skill's internal nodes are isolated.

If `intent_router` returns no matching skill (vague or off-topic query), the graph falls back to the baseline RAG flow (retrieval → synthesis → safety) without a specific skill — same as the current [ADR-0028](0028-multi-agent-role-decomposition.md) path.

### Naming, versioning, lifecycle

- Directory: `sportlegion_ai/skills/{snake_case_name}/`.
- Version in `skill.py` as a class attribute (semver).
- Breaking contract changes (input/output schema) = major bump. Additive prompt changes = minor. Patch for internal refactors.
- Deprecation: moved to `sportlegion_ai/skills/_archive/` with a `sunset_date`. `intent_router` stops routing to it 30 days before sunset; removal is a clean delete.
- Langfuse records the skill name+version on every trace; replayability is guaranteed as long as the skill version is still in the repo (trivially, since git).

### Composition rules

- A skill **may** call tools directly (that's the point).
- A skill **may** invoke another skill — but with a depth cap of 2. No recursion, no skills-calling-skills-calling-skills. If a flow needs that depth, it's probably a new top-level skill.
- A skill **does not** reach outside its declared `required_tools`. Enforced by passing a scoped ToolRegistry subset into the skill at instantiation — a skill that tries to call an undeclared tool raises at runtime and the trace is flagged.
- A skill **does not** write to Postgres directly. All writes go through events per [ADR-0053](0053-ai-integration-patterns.md). Skills produce structured outputs; a consumer (or the admin UI, or the user clicking "confirm") turns them into state changes.

### Observability

- `ai_skill_invocation_total{skill_name, version, outcome}` — counter. `outcome ∈ {success, failed, fallback, timeout}`.
- `ai_skill_duration_seconds{skill_name, version}` — histogram.
- `ai_skill_tool_calls_total{skill_name, tool_name, outcome}` — which tools each skill actually uses. Surfaces drift from declared `required_tools`.
- Langfuse: each skill invocation opens a nested span. The skill's internal LLM calls, retrievals, and tool calls are children of that span.

### Testing discipline

Each skill ships with three layers:

1. **Unit tests** (`tests/skills/{name}/test_unit.py`): mock all tools, test the subgraph's transitions and schema validation. Fast, runs on every PR.
2. **Integration tests** (`tests/skills/{name}/test_integration.py`): real tools against a test Postgres + Qdrant fixture, mocked LLM with deterministic structured output. Medium speed, runs on PRs touching the skill.
3. **Eval set** (`sportlegion_ai/eval/skills/{name}/`): real LLM, labelled input/output pairs, pass/fail by output-schema match + domain-specific scoring (e.g., "proposed slot is within the requested window"). Gated per [ADR-0040](0040-fine-tuning-strategy.md); re-runs on prompt changes ([ADR-0048](0048-prompt-versioning-and-lifecycle.md)) and model upgrades ([ADR-0049](0049-ai-model-version-pinning.md)).

### Relationship to agents

- Agents ([ADR-0028](0028-multi-agent-role-decomposition.md)) are long-lived, stateful roles with their own system prompts.
- Skills are invocation-shaped capabilities that agents (primarily Synthesis) use.
- The Retrieval Agent rarely hosts skills — it's more of a fixed pipeline (retrieve → rerank → grounding check → optional critic loop per [ADR-0050](0050-self-rag-critic-loop.md)).
- The Safety Agent hosts no skills — it's a reviewer, not a doer.
- Synthesis Agent is where skills live.

## Consequences

**Easier:**
- New capabilities are added at skill granularity — one directory, one contract, one eval set. Reviewable in isolation.
- Observability dashboards have a stable dimension (`skill_name`) that maps to user-facing capabilities.
- The Synthesis Agent prompt stays small — it dispatches to skills instead of inlining procedural knowledge.
- Write-path discipline preserved by construction: skills are composition, not an escape hatch for autonomous writes.

**Harder:**
- More files, more structure. A "simple" capability now needs a schema, a graph, an eval set, a CHANGELOG entry. Discipline tax on the first few; becomes natural after.
- Dependency graph between skills (one skill invoking another) needs depth-cap enforcement and test coverage for the compound paths.
- Eval matrix grows: N skills × M prompts × K models. Mitigated by selective re-run (CI only re-evals skills whose prompts or models changed).

## Alternatives considered

### Inline chains inside Synthesis prompts

One big Synthesis prompt that says "if the user asks for availability, do these steps." Scales badly: the prompt grows, testing becomes model-quality-dependent, observability is lost in prose. **Rejected.**

### Agent with free tool access

Let the Synthesis Agent call any tool in any order. Great until the agent wanders into an unbounded tool-use loop or an injection-fuelled tool chain. Incompatible with [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) posture. **Rejected.**

### LangChain Runnable-per-capability without a skill registry

Same shape, no inventory, no observability dimension, no governance. We'd lose the "what skills do we have?" answer. **Rejected.**

### Microservice-per-skill

Over-engineered for our scale. Skill boundaries are library boundaries; a microservice boundary would be justified only if skills had wildly different runtime profiles or ownership. **Rejected.**

### Extend tools to be larger and composite

Would blur the [ADR-0026](0026-tool-calling-scope-and-injection-defense.md) tool discipline (narrow, read-only, 4KB output cap). Composite logic belongs above tools, not inside them. **Rejected.**
