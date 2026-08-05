# Diagrams

> First-class diagram artefacts for SportLegion. Narrative docs ([ARCHITECTURE.md](../ARCHITECTURE.md), [DESIGN.md](../DESIGN.md), various ADRs) embed selected diagrams inline; this directory is the canonical source and hosts the longer or more specialised diagrams that don't fit inline.

## Conventions

### Tooling

- **Mermaid is the only format.** It renders inline in GitHub markdown, VS Code previews it natively, and it is already used throughout [ARCHITECTURE.md](../ARCHITECTURE.md) and [DESIGN.md](../DESIGN.md). Files use the `.mmd` extension.
- **No second format.** A diagram nobody can preview in the pull request that changes it stops being reviewed, and a rendering toolchain that exists only in a README rots faster than the diagrams do. If a diagram genuinely outgrows Mermaid, the honest move is to split it, not to introduce a format with a pipeline behind it — and that decision belongs in an ADR, not here.
- Hand-drawn images (`.png`, `.svg`) are acceptable for one-off illustrations but are not version-controlled source — any diagram whose content matters structurally is authored as Mermaid so changes are diffable.

### Categories

- **C4 model** — three levels we use: Context (system as a whole), Container (processes and stores), Component (internals of one container). Level 4 (code diagrams) is not maintained because code is the source of truth at that level.
- **State diagrams** — for any entity with a non-trivial lifecycle (Booking, Payment).
- **Sequence diagrams** — for critical multi-service flows (booking creation, AI query, failover).
- **Deployment diagrams** — for the runtime topology (three-host active-active from [ADR-0031](../adr/0031-active-active-application-deployment.md)).
- **Data flow diagrams** — for cross-cutting data movement (CDC from [ADR-0035](../adr/0035-analytics-boundary-cdc.md)).

### Naming

- Files named `{category}-{subject}.mmd`, kebab-case.
- C4 levels: `c4-context`, `c4-container`, `c4-component-{service}`.

### Keeping diagrams honest

A diagram that describes something that doesn't exist is worse than no diagram. Two rules:

1. **Every diagram references the ADR or doc that is its source of truth** (commented at the top of the `.mmd` file). When the ADR changes, the diagram is on the checklist for review.
2. **A diagram lives under the Proposed / Accepted status of the artefact it documents.** A diagram of a Proposed topology is itself provisional — it describes intent, not current reality. The header comment in the file names this.

## Index

The files below are the seed diagram set. As ADRs move to Accepted and code lands, each diagram is revisited for consistency with reality.

| File | Category | Source of truth | Notes |
| --- | --- | --- | --- |
| [`c4-context.mmd`](c4-context.mmd) | C4 Context | [README.md](../../README.md), [DESIGN.md](../DESIGN.md) | Actors and external systems around SportLegion as a whole. |
| [`c4-container.mmd`](c4-container.mmd) | C4 Container | [ARCHITECTURE.md](../ARCHITECTURE.md) | Application services + stores + external dependencies. |
| [`c4-component-booking.mmd`](c4-component-booking.mmd) | C4 Component | [DESIGN.md](../DESIGN.md), [ADR-0002](../adr/0002-service-boundaries.md) | Internals of `sportlegion_booking`. |
| [`booking-state-machine.mmd`](booking-state-machine.mmd) | State | [DESIGN.md §Core domain model](../DESIGN.md), [ADR-0004](../adr/0004-booking-conflict-detection.md) | `DRAFT → HOLD → CONFIRMED → …` lifecycle. |
| [`active-active-deployment.mmd`](active-active-deployment.mmd) | Deployment | [ADR-0031](../adr/0031-active-active-application-deployment.md), [ADR-0019](../adr/0019-postgres-ha-patroni-etcd.md) | Three-host topology with Cloudflare LB. |
| [`cdc-data-flow.mmd`](cdc-data-flow.mmd) | Data flow | [ADR-0035](../adr/0035-analytics-boundary-cdc.md) | OLTP → Debezium → RabbitMQ → ClickHouse. |
| [`ai-answer-flow.mmd`](ai-answer-flow.mmd) | Data flow | [ADR-0016](../adr/0016-rag-as-langgraph-stategraph.md), [ADR-0024](../adr/0024-multi-provider-chat-model-router.md), [ADR-0028](../adr/0028-multi-agent-role-decomposition.md), [ADR-0043](../adr/0043-reranker-cohere-with-bge-fallback.md) | LangGraph answer flow with multi-agent decomposition and reranker. |

## Adding a new diagram

1. Decide category; use the naming convention.
2. Top of file: header comment naming the source-of-truth ADR(s) and the status (`Provisional` while those ADRs are Proposed).
3. If the diagram is referenced from a narrative doc, add a link in the narrative and keep the diagram authoritative.
4. Update this index table in the same PR.

## Rendering

Mermaid renders natively in GitHub and in most editors, so reading a diagram needs no tooling at all. Rendering locally is worth doing for one reason — it is the only way to find out that a diagram **fails to parse**, which GitHub reports as a silent blank box:

```bash
# renders every diagram to SVG; a non-zero exit means one of them is broken
npx -y -p @mermaid-js/mermaid-cli mmdc -i docs/diagrams/active-active-deployment.mmd -o /tmp/out.svg
```

CI does not render diagrams. That is a deliberate gap rather than an oversight: the check would need a headless browser in the runner to catch a class of error that a preview in the pull request already surfaces to the author. Worth revisiting if a broken diagram ever reaches `master`.
