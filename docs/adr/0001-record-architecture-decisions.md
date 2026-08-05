# 0001. Record architecture decisions in ADRs

- **Status:** Accepted
- **Date:** 2026-04-01
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-01 — Accepted.

## Context

SportLegion is a moderately sized system with three services, a non-trivial domain model, and several cross-cutting concerns (auth, observability, internationalisation, deployment topology). As it evolves, we will make many design choices whose *reasoning* is more valuable than the chosen answer alone: "why did we separate Service from FacilitySessionPrice?", "why is User.home_region an enum rather than a FK?", "why JSONB i18n instead of a translations table?"

A commit message is too compressed to carry that reasoning. A README risks turning into a long, out-of-date narrative. Scattering rationale across code comments is worse — it decays silently.

A lightweight, append-only ledger of decisions, each focused on a single choice, preserves the reasoning next to the code and survives refactors.

## Decision

We maintain Architecture Decision Records in `docs/adr/`, following the format popularised by Michael Nygard.

- Each non-trivial architectural decision gets its own ADR file.
- Filenames are `NNNN-kebab-case-title.md`, numbered sequentially starting from 0001.
- Each ADR contains: a short title, status (`Proposed`, `Accepted`, `Deprecated`, `Superseded by ADR-NNNN`), date, deciders, context, the decision itself, consequences, and alternatives considered.
- Superseding an ADR updates both files' status fields; the old file is kept for historical context.
- ADRs are reviewed through the same PR process as code.

## Consequences

**Easier:**

- Onboarding contributors: the index of ADRs is a curated tour of the system's "why".
- Revisiting decisions: a dated record makes it obvious which constraints still hold and which have lapsed.
- Code review: PRs that change an architectural property link the relevant ADR in the description, giving reviewers a concrete reference point.

**Harder:**

- Writing an ADR is additional work and requires judgement about what counts as "non-trivial". We accept this cost; the habit of articulating the decision forces better decisions.
- A poorly written ADR is worse than none — it looks authoritative but misleads. Reviewers should treat ADR prose with the same scrutiny as code.

## Alternatives considered

### Rely on commit messages and PR descriptions

Simpler but brittle. PR descriptions move off-screen over time and commit messages are optimised for *what* changed, not *why* a design is the way it is.

### Maintain a single long-form DESIGN.md

Fits small systems. Scales poorly: it either grows into an unreviewable monolith or fragments into sections that drift out of sync with the code.

### Use an external wiki or Notion

Decouples the rationale from the code, making drift likely. Also forces a separate access path and review workflow.

Keeping ADRs in the repository, versioned alongside the code they describe, is the cheapest option that keeps rationale and implementation co-located.
