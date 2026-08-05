# 0070. Inter-service contracts: OpenAPI 3.1 + JSON; why we don't adopt gRPC, GraphQL, tRPC, or ConnectRPC

- **Status:** Accepted
- **Date:** 2026-04-26
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-26 — Accepted (this ADR documents a decision that is in force *now* — what we use and what we deliberately do not adopt; non-adoption applies the moment the ADR lands).

## Context

The 2026 landscape for inter-service and client-facing contracts has fragmented into five well-established options, each with a distinct trade-off centre:

- **REST + OpenAPI 3.1 + JSON** — the contract surface most teams already use; ~66% of teams in 2026 surveys cite it as their default for public and partner APIs. FastAPI generates OpenAPI 3.1 automatically.
- **gRPC** (Protobuf over HTTP/2) — performance-tier internal microservices; ~25% adoption. 5-10× throughput vs REST on tight internal loops; native bidirectional streaming.
- **GraphQL** (typed query graph) — ~40% pilot in 2026 for complex frontend aggregation. Solves the "one frontend view fetches data from N backend resources" problem.
- **tRPC** — TypeScript-first end-to-end-typed RPC. Frontend ↔ backend in single TS codebase.
- **ConnectRPC** — gRPC-compatible plus HTTP/JSON-debuggable; emerging 2026 alternative. The Python implementation is still at RFC stage.

Our profile:

- **Three Python services** (`sportlegion_booking`, `sportlegion_bot`, `sportlegion_ai`), all FastAPI-based.
- **Internal inter-service throughput**: tens of req/s peak (bot ↔ booking, ai ↔ booking, booking ↔ ai). Far from the throughput regime where gRPC's binary encoding pays for itself.
- **Public API**: yes — the booking service exposes a versioned REST surface ([ADR-0036](0036-api-versioning-and-deprecation.md)) consumed by bot, future web frontend, and partner integrations.
- **Browser-facing**: yes — web frontend is on the [ROADMAP](../ROADMAP.md) Beyond-Phase section.
- **Polyglot?**: no. Repository policy is Python-only for engineering artefacts ([CONTRIBUTING.md](../../CONTRIBUTING.md)).
- **Streaming need**: SSE on the AI service ([ADR-0053](0053-ai-integration-patterns.md)) covers the streaming-typing UX. No bidirectional streaming required.
- **Async event-driven**: RabbitMQ ([ADR-0017](0017-rabbitmq-event-bus.md)) handles every async fan-out; we're not trying to do that over RPC.
- **Team size**: single maintainer.

The natural temptation in 2026 is to adopt gRPC "because it's modern" or GraphQL "because frontend flexibility". This ADR documents the deliberate choice **not** to. The reasoning is the value: an unrecorded non-adoption gets re-proposed on every new service, and without stated re-evaluation triggers there is no principled moment to change the answer.

## Decision

### REST + OpenAPI 3.1 + JSON remains the sole inter-service contract format

`sportlegion_booking` exposes a versioned REST API ([ADR-0036](0036-api-versioning-and-deprecation.md)). FastAPI generates OpenAPI 3.1 from Pydantic models ([ADR-0046](0046-dto-layering-and-mapping.md)). All inter-service traffic — bot ↔ booking, ai ↔ booking — and all public API traffic uses the same JSON-over-HTTPS contract. Authentication is JWT ([ADR-0014](0014-auth-jwt-rotation.md)).

The detailed schema-first pipeline (CI publish, cross-service codegen, breaking-change detection, contract tests) lives in [ADR-0036](0036-api-versioning-and-deprecation.md) §Schema-first pipeline (added in the 2026-04-25 amendment).

gRPC, GraphQL, tRPC, ConnectRPC, and similar alternative contract formats are **not adopted** — not as supplements, not as transports for "specific high-frequency paths", not for browser-facing APIs.

### Comparison matrix

| Criterion | REST + OpenAPI 3.1 (ours) | gRPC | GraphQL | tRPC | ConnectRPC |
| --- | --- | --- | --- | --- | --- |
| Contract format | OpenAPI 3.1 + JSON Schema | Protobuf | SDL (GraphQL Schema) | TypeScript types | Protobuf |
| Wire format | JSON over HTTP/1.1 or HTTP/2 | Binary Protobuf over HTTP/2 | JSON over HTTP/1.1 | JSON over HTTP/1.1 | JSON or Binary, HTTP/1.1 or HTTP/2 |
| Browser-friendly | Native (fetch + JSON) | Requires gRPC-Web proxy | Native | Native (TS-only) | Native (Connect protocol) |
| ASGI / FastAPI compatible | First-class | **Incompatible — needs separate server** (HTTP/2 low-level details ASGI doesn't expose) | First-class via Strawberry / Ariadne | N/A (TS-only) | Partial — Python implementation in RFC stage |
| Polyglot codegen | Yes (OpenAPI Generator: 50+ targets) | Yes (Protobuf: 11 native targets) | Yes (GraphQL Code Generator) | TypeScript only | Yes (Buf-managed targets) |
| Throughput on internal calls | Baseline | 5-10× faster | ~Equal to REST | ~Equal to REST | ~Equal to gRPC |
| Bandwidth (binary encoding) | JSON overhead | 60-80% smaller | JSON overhead | JSON overhead | Both modes available |
| Streaming | SSE one-way | Bidirectional native | Subscriptions (over WS) | Subscriptions | Bidirectional native |
| Schema evolution discipline | Strong (OpenAPI 3.1 + RFC 9745/8594 deprecation per [ADR-0036](0036-api-versioning-and-deprecation.md)) | Strong (Protobuf field-number rules) | Medium (SDL deprecation directives) | Medium (TS source) | Strong (inherited from Protobuf) |
| Debugging / curl-friendly | First-class | Requires `grpcurl` or proxy | First-class | First-class | First-class |
| Mature Python tooling | FastAPI + Pydantic + Schemathesis (2025+) | `grpcio` + `grpcio-tools`; not async-native vs ASGI | Strawberry / Ariadne (mature) | N/A | RFC-005 stage |
| Operational footprint | Existing FastAPI servers | Separate gRPC servers per service | Existing FastAPI + GQL layer | N/A | Either separate or via FastAPI middleware |
| Team-size cost | Low (every Python dev knows it) | High (specialist required per 2026 industry surveys) | Medium (frontend-team familiar) | Low (TS-team) | Medium |
| Vendor / ecosystem lock | Open standard, vendor-neutral | Open standard but Buf.build is the dominant tooling | Open standard | Open-source library, single vendor (TC39-aligned) | Buf.build-driven |

### Why not gRPC

Industry research is unambiguous in 2026: **"gRPC is the wrong choice for small teams without gRPC experience"** is a direct quote from multiple comparison guides. For SportLegion specifically, every gRPC win is irrelevant or unavailable:

- **Polyglot codegen** — gRPC's headline win. We have one language. Win evaporates.
- **Throughput** — 5-10× of nothing-meaningful is still nothing-meaningful. Our internal RPS is in the tens, not thousands. REST p99 is well within budget at this scale.
- **Bidirectional streaming** — we have one streaming use case (AI assistant typing), and SSE already covers it cleanly via [ADR-0053](0053-ai-integration-patterns.md).
- **Browser** — gRPC requires gRPC-Web proxy; gRPC-Web has no native bidirectional streaming; ConnectRPC fixes this but the Python side is still in RFC stage.
- **ASGI mismatch** — gRPC requires HTTP/2 low-level details that ASGI does not expose. We would need to run a *separate* gRPC server alongside every FastAPI app. Doubles deployment surface, doubles operational complexity, doubles security review.
- **Solo team** — operational and design overhead of two contract systems on a one-person project is a productivity tax.

The rejection is contextual. gRPC is the right tool for: high-throughput internal microservices, polyglot environments, low-latency streaming. SportLegion is none of those today.

### Why not GraphQL

GraphQL solves the "single frontend view fetches data from N backend resources via one round-trip" problem. SportLegion's clients (bot, web, partner integrations) fetch concrete resources — booking by id, availability slots for a (trainer, date), sport catalog by region. They do not compose complex multi-aggregate views per render.

The cost — schema-evolution complexity, n+1 query traps, learning curve for both backend and frontend — is real. The benefit, for our access patterns, is small. **Rejected.**

If a future product surface (admin analytics dashboard with deeply aggregated cross-entity views) actually needs GraphQL semantics, it would land as a parallel layer over the existing REST API, not a replacement of it. ADR amendment at that point.

### Why not tRPC

TypeScript-first end-to-end-typed RPC. Brilliant for full-stack TypeScript codebases. Our backend is Python; tRPC has no Python adapter and no plan for one. Out of scope by language. **Rejected.**

### Why not ConnectRPC (yet)

ConnectRPC is the genuinely interesting 2026 development — gRPC-compatible binary efficiency *plus* HTTP/JSON-debuggable wire format. Many of gRPC's developer-experience pain points are addressed.

But:

- **Python ConnectRPC is at RFC-005 stage** (per ConnectRPC governance docs). Not yet production-stable.
- ConnectRPC's wins (Connect protocol that browsers can call, gRPC-Web bridge, debuggability) presume a polyglot-frontend reality we don't have.
- Our scale doesn't need Protobuf binary encoding.

**Deferred** with explicit re-evaluation triggers (below) rather than rejected outright.

### Re-evaluation triggers

This ADR documents a decision in force *now*. It is **not** a permanent rejection. Re-evaluate if any of the following hold:

- A non-Python service is added (Go performance-critical component, Rust ingestion path, etc.) and shared schemas across languages become operationally painful.
- Sustained internal RPS between any two services exceeds **5,000 req/s** for ≥ 30 days, with REST latency on the critical path exceeding budget.
- A bidirectional streaming requirement appears that SSE cannot satisfy (e.g., real-time collaborative coach session log with two-way edits).
- The web frontend (Phase B per [ROADMAP](../ROADMAP.md)) introduces a complex aggregation surface where GraphQL's deep-fetch semantics would meaningfully reduce frontend code.
- Python ConnectRPC reaches stable-1.0 *and* one of the above triggers fires.

If any condition holds, this ADR is superseded by a new ADR documenting the substitution or addition with the specific pattern, scope, and trade-offs named.

### What this ADR is not

- It is **not** a claim that gRPC or GraphQL are bad technologies. They are excellent for their respective fits. We are explicit about *our* fit.
- It is **not** a freeze on contract evolution. The "re-evaluation triggers" section is the explicit re-opening contract.
- It is **not** a reason to skip schema rigour. We adopt OpenAPI 3.1 with the same discipline that gRPC users adopt Protobuf — the *format* is JSON over HTTP, the *contract* is just as strict (see [ADR-0036](0036-api-versioning-and-deprecation.md) §Schema-first pipeline amendment).

## Consequences

**Easier:**
- Single contract format across the stack — no two-system maintenance tax.
- FastAPI native OpenAPI generation, no separate spec maintenance.
- Browser, curl, Postman, Insomnia all "just work" for debugging — no special tooling.
- All-Python team operates one mental model.
- Schema-first pipeline ([ADR-0036](0036-api-versioning-and-deprecation.md) §amendment) gives us cross-service codegen, breaking-change detection, and contract tests on top of REST without adopting a different protocol.

**Harder:**
- We will hit a real throughput wall before gRPC users do, if the traffic profile shifts to high-volume production. The re-evaluation triggers are the safety valve.
- "Why not gRPC?" is a recurring question; the answer has to stay the explicit trade-off analysis in this ADR, which means keeping the analysis current as the protocols evolve.
- ConnectRPC's developer-experience improvements pass us by until Python implementation matures.

## Alternatives considered

### Adopt gRPC for internal services only (REST external, gRPC internal)

The "smart hybrid" pattern in 2026 industry guidance. Concrete cost for SportLegion: separate gRPC server alongside every FastAPI server, two contract systems to evolve in parallel, polyglot codegen we don't need (single language), browser-incompatible (the future web frontend cannot call gRPC without a proxy). Concrete benefit: 5-10× throughput on internal calls — at sub-100 RPS this is irrelevant. **Rejected.**

### Adopt GraphQL for the future web frontend

Worth taking seriously when the frontend lands. For now: web frontend is in Beyond-Phase ROADMAP territory, and our access patterns (concrete resource fetches, not aggregate-view composition) suggest GraphQL would be over-engineered even then. **Deferred** with re-evaluation at frontend-spec time. If GraphQL is justified, it lands as a layer above REST, not a replacement.

### Adopt ConnectRPC now

Most attractive option in 2026 if Python ConnectRPC were stable. It isn't (RFC-005 stage). Premature adoption of an emerging protocol on a critical-path contract is exactly the kind of decision worth deferring. **Rejected for now**, named in re-evaluation triggers.

### Adopt tRPC

Requires a TypeScript backend. We have Python. Out of scope by language. **Rejected.**

### Skip OpenAPI; use ad-hoc REST without strict schemas

Cheaper to start; expensive to maintain. Schema drift across three services with hand-written DTOs is exactly the failure mode [ADR-0046](0046-dto-layering-and-mapping.md) is set up to prevent. OpenAPI 3.1 + Pydantic is the right level of rigour for our scale. **Rejected with prejudice.**

### Maintain hand-written client SDKs in each consuming service

Bot manually defines DTOs for booking endpoints; AI service does the same. Drift becomes inevitable. The schema-first pipeline ([ADR-0036](0036-api-versioning-and-deprecation.md) §amendment) eliminates this with cross-service codegen from a single OpenAPI source of truth. **Rejected** in favour of codegen.
