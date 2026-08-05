# 0055. No CrewAI, no AutoGen — LangGraph remains the sole orchestration framework

- **Status:** Accepted
- **Date:** 2026-04-23
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-23 — Accepted (this ADR documents a decision that is in force *now* — what we do not adopt, and why; non-adoption applies the moment the ADR lands).

## Context

The multi-agent ecosystem in 2026 is fragmented. The candidates worth taking seriously alongside LangGraph:

- **CrewAI** — role-play–oriented multi-agent framework. Agents have `role`, `goal`, `backstory`; "crew" composes them with `Task` objects. Easy to prototype, popular in tutorials.
- **AutoGen (Microsoft)** — conversation-pattern framework with `GroupChat`, `UserProxyAgent`, `AssistantAgent`. Strong on dynamic multi-turn conversations between agents.
- **OpenAI Swarm** (now `openai-agents` SDK) — minimal agent handoff library; OpenAI-tied.
- **Smolagents (HuggingFace)** — code-action agents; orthogonal niche.

We have already established LangChain primitives + LangGraph orchestration + Langfuse observability ([ADR-0022](0022-langchain-langgraph-role-split.md)) and a custom three-agent decomposition over LangGraph ([ADR-0028](0028-multi-agent-role-decomposition.md)) plus a skill abstraction ([ADR-0052](0052-ai-skills-above-tools.md)) and a debate subgraph pattern ([ADR-0054](0054-multi-agent-debate.md)). Every multi-agent shape we need is expressible in LangGraph today.

The natural temptation is to add CrewAI or AutoGen "as a complement" — different patterns for different problems, more tools in the toolbox. This ADR documents the deliberate choice **not** to. The reasoning is what makes it worth writing down: a non-adoption that is never recorded gets re-proposed every few months, and the re-evaluation criteria that would legitimately reopen it never exist.

## Decision

### LangGraph remains the only multi-agent orchestration framework in this repository

CrewAI, AutoGen, OpenAI Swarm/`openai-agents`, and similar role-play / conversation frameworks are not adopted, not as substitutes, not as supplements.

### Why not as a substitute

| Criterion | LangGraph | CrewAI | AutoGen |
| --- | --- | --- | --- |
| State model | Typed `TypedDict` / Pydantic, explicit per-edge transitions | Implicit per-task context, role-bound | `GroupChatManager`-managed message history |
| Control flow | Explicit `add_edge` / `add_conditional_edges`; static graph | Implicit task ordering by dependency | Speaker-selection function (often LLM-decided) |
| Determinism | High — same state, same edges, same outcome | Medium — task-result shape varies with role-play prose | Low — speaker selection often LLM-driven, non-deterministic |
| Type-safety | First-class via Pydantic state | Limited — role/goal as strings | Limited — message dicts |
| Checkpointing | Native via `Checkpointer` (Postgres / Redis / SQLite) | Add-on, less mature | Native but designed for conversation, not workflow |
| Observability hook surface | OTel + Langfuse callbacks at every node | Callback hooks, less granular | Callback hooks, conversation-shaped |
| Failure isolation | Per-node retry / fallback edges | Per-task; coarser | Per-message; coarser still |
| Production maturity (2026) | High — used in many self-hosted production stacks | Medium — strong in demos, fewer production references self-reported | Medium — Microsoft-backed, evolving rapidly |

For our problem shape — typed RAG pipeline, mandatory structured output ([ADR-0025](0025-structured-output-default.md)), mandatory observability ([ADR-0018](0018-opentelemetry-collector.md)), mandatory replayability ([ADR-0048](0048-prompt-versioning-and-lifecycle.md)), explicit retry caps ([ADR-0028](0028-multi-agent-role-decomposition.md), [ADR-0050](0050-self-rag-critic-loop.md), [ADR-0054](0054-multi-agent-debate.md)) — LangGraph's typed-state, explicit-edge model is the right fit. CrewAI's role-play abstraction reads cleaner in tutorials but pushes state and control into prose strings, where it cannot be statically validated. AutoGen's conversation metaphor is excellent for open-ended agent-to-agent dialogue and weaker for the strict pipeline shapes that dominate our flows.

### Why not as a supplement

The strongest argument for adding CrewAI or AutoGen "alongside" LangGraph is "different shapes for different problems." We reject it on three grounds:

1. **Two-framework tax.** Every contributor has to learn two orchestration models, two debugging patterns, two observability integrations, two test harnesses. The mental-model cost is paid on every PR that touches AI code; the framework benefit is enjoyed once.
2. **Pattern overlap.** The three patterns we'd reach for CrewAI/AutoGen to express — debate (covered by [ADR-0054](0054-multi-agent-debate.md)), agent handoff with shared memory ([ADR-0028](0028-multi-agent-role-decomposition.md) RunState envelope), role-played personas (a stance prompt is a persona) — are all implementable in LangGraph with the abstractions we already have. Implementing them twice does not produce two correct ways; it produces two slightly-wrong ways that drift.
3. **Observability fragmentation.** Langfuse + OTel integrate cleanly with LangGraph callbacks. Both CrewAI and AutoGen have their own integration paths; running them produces traces that need cross-correlation work to live in one dashboard. A single trace_id across the stack is too valuable to give up for orchestration syntactic sugar.

### What we keep an eye on

This is not a permanent rejection. Re-evaluate if any of the following hold:

- A genuinely needed pattern is meaningfully harder in LangGraph than in CrewAI/AutoGen — concretely, an agent topology where edges are *generated by the model at runtime* (dynamic agent spawning, dynamic handoff networks). LangGraph supports this via dynamic edges, but the ergonomics may shift.
- LangGraph stalls or its maintainership weakens. Tracked via dependency-security and ecosystem monitoring ([ADR-0037](0037-dependency-security-and-sbom.md)).
- A CrewAI / AutoGen feature lands that materially raises a quality bar (e.g., a debate / verification primitive that reproducibly outperforms our [ADR-0054](0054-multi-agent-debate.md) implementation across our eval gate).

If any condition triggers, this ADR is superseded by an ADR documenting the substitution or addition with the specific pattern and trade-off named.

### What this ADR is not

- It is **not** a claim that CrewAI or AutoGen are bad frameworks. They are good frameworks with different design centres.
- It is **not** a claim that LangGraph is universally superior. It fits our requirements; another team's requirements may fit CrewAI better.
- It is **not** a freeze on revisiting orchestration choices. The "what we keep an eye on" section is the explicit re-evaluation contract.

## Consequences

**Easier:**
- Single mental model for AI orchestration across the codebase.
- Single observability surface (Langfuse + OTel) without bridging.
- A reviewer reading any AI PR can apply the same set of LangGraph patterns instead of "is this code in framework A or framework B?"
- The rejection is recorded with its criteria: typed state and explicit edges fit the SLO and observability constraints, and the conditions that would reopen the question are written down rather than rediscovered.

**Harder:**
- Patterns native to CrewAI / AutoGen (e.g., free-form agent group-chat, role-play with rich personas) require slightly more code to express in LangGraph. Trade-off accepted — the code is explicit and reviewable.
- Onboarding a contributor coming from a CrewAI/AutoGen background takes a translation step. The skill and debate ADRs ([ADR-0052](0052-ai-skills-above-tools.md), [ADR-0054](0054-multi-agent-debate.md)) are written to make that translation cheap.

## Alternatives considered

### Adopt CrewAI as a supplement for "creative" tasks

Use LangGraph for pipelines, CrewAI for narrative/marketing copy generation. Concrete cost: maintain two orchestration patterns, two debugging contexts, two trace shapes. Concrete benefit: marginal — narrative tasks are well-served by a single-agent prompt with a strong persona, no orchestration framework needed. **Rejected.**

### Adopt AutoGen for agent-to-agent debate

AutoGen's `GroupChat` is debate-flavoured out of the box. Considered as the implementation of [ADR-0054](0054-multi-agent-debate.md). The structured outputs, hard caps, and budget-tracking we require would have to be bolted onto AutoGen's conversation model — at which point we're back to writing the LangGraph equivalent inside AutoGen. **Rejected** in favour of a native LangGraph DebateGraph.

### Adopt OpenAI Swarm / `openai-agents`

Vendor-tied (OpenAI-only); incompatible with multi-provider routing ([ADR-0024](0024-multi-provider-chat-model-router.md)). **Rejected** with prejudice.

### Wait six months and pick the winning ecosystem

Tempting but defers a decision that is currently clean. The fragmentation may not converge; LangGraph's typed-graph approach is differentiated enough to remain viable regardless. **Rejected** in favour of committing now and reopening if the listed re-evaluation triggers fire.
