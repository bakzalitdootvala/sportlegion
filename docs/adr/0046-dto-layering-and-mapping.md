# 0046. DTO layering and mapping discipline

- **Status:** Proposed
- **Date:** 2026-04-22
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-22 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

FastAPI + Pydantic gives an easy path to "declare a model class, use it everywhere" — as a request body schema, as a SQLAlchemy ORM model, as a response serialiser. That path produces the most common long-running API design failure: the **domain model and the API contract become the same class**. Every schema change propagates automatically to wire format; every wire-format tweak forces a domain-model change; backward compatibility becomes impossible without forking.

The correct pattern is a strict **DTO layer** separating three concerns:

1. **Request DTOs** — incoming wire format. Validated on arrival, never stored as-is.
2. **Domain models** — business logic, invariants, state transitions. The SQLAlchemy ORM layer belongs here. Never serialised to clients directly.
3. **Response DTOs** — outgoing wire format. Composed explicitly from domain models by mapping code, versioned alongside the API ([ADR-0036](0036-api-versioning-and-deprecation.md)).

The API versioning policy ([ADR-0036](0036-api-versioning-and-deprecation.md)) is only enforceable if DTOs are the unit of versioning. Without a strict layer, adding a new field to a Booking model to support a v2 endpoint silently changes what v1 clients receive.

## Decision

### Three layers, no cross-boundary leaks

- **`*RequestDTO`** — Pydantic `BaseModel` with validators. Consumed by FastAPI from the request body or query params.
- **`*DomainModel` / `Booking` / `Trainer` / etc.** — SQLAlchemy ORM models. Carry business state and behaviour. Never exposed to clients directly. A route handler receives a request DTO, uses it to drive domain behaviour, returns a response DTO.
- **`*ResponseDTO`** — Pydantic `BaseModel`. Composed explicitly in the route handler or service layer from domain model instances.

Cross-layer leaks that this ADR forbids:

- A route handler returning an ORM model directly (`return booking` where `booking` is SQLAlchemy). Even if Pydantic is configured to `from_attributes=True`, this couples the wire format to ORM shape. **Rejected.**
- A DTO inheriting from a domain model, or vice versa. The two diverge over time; inheritance makes the divergence silent. **Rejected.**
- A service function accepting a `RequestDTO` (the wire format) and using it directly to build SQLAlchemy objects. Validation, translation, and defaulting live in the mapping layer, not the business layer. **Rejected.**

### Versioning: DTOs are the versioned artefact, domain models are not

DTOs are namespaced by API version:

```
sportlegion_booking/
  api/
    v1/
      dtos/
        booking.py        # BookingCreateRequestV1, BookingResponseV1
        availability.py
        auth.py
      routes/
        bookings.py
    v2/
      dtos/
        booking.py        # BookingResponseV2 — added `reminder_window_minutes` field
      routes/
        bookings.py
  domain/
    booking.py            # class Booking(Base) — one and only
    trainer.py
```

The domain model does not know about versions. `Booking` is one class. `BookingResponseV1` and `BookingResponseV2` are different DTOs composed from the same domain model by different mappers. A domain-model field added in v2 is simply not referenced by the v1 response composer; a v1 client never sees it.

When v1 is sunset per [ADR-0036](0036-api-versioning-and-deprecation.md), `api/v1/` is deleted. Domain model and v2 DTOs remain.

### Naming convention

| Pattern | Role |
| --- | --- |
| `{Entity}CreateRequestDTO` | POST body for creating the entity |
| `{Entity}UpdateRequestDTO` | PATCH body for updating |
| `{Entity}ResponseDTO` | GET / POST response envelope |
| `{Entity}ListResponseDTO` | List-endpoint response (includes pagination) |
| `{Entity}SummaryDTO` | Compact response used inside other responses (e.g., trainer summary inside booking response) |
| `{Action}CommandDTO` | Action-shaped operations (e.g., `ConfirmBookingCommandDTO`) where RESTful naming doesn't fit |

Suffix is always explicit — no generic `*DTO` alone, no `*Schema` (too close to Pydantic's internal `__pydantic_schema__`). The suffix encodes direction (`Request` vs `Response`) so a reader instantly knows which side owns it.

### Mapping: hand-written, not auto

Every mapping between a domain model and a DTO is a hand-written function:

```python
# sportlegion_booking/api/v1/mappers/booking.py

from sportlegion_booking.domain.booking import Booking
from sportlegion_booking.api.v1.dtos.booking import BookingResponseV1, MasterSummaryDTO


def booking_to_response_v1(booking: Booking) -> BookingResponseV1:
    return BookingResponseV1(
        id=booking.id,
        start_at=booking.start_at,
        end_at=booking.end_at,
        status=booking.status,
        trainer=MasterSummaryDTO(
            id=booking.trainer.id,
            name=booking.trainer.name_i18n.get_for(booking.user.preferred_locale),
        ),
        price_total=booking.price_total,
        currency=booking.currency,
    )
```

Auto-mappers (`pydantic-factories`-style field-by-field copying, `SQLAlchemyAutoSchema` from marshmallow-sqlalchemy) are **rejected**. Reasons:

- Silent field propagation — a new column added to the domain model automatically appears in the response, defeating the point of the DTO layer.
- Type coercion surprises (a `Decimal` silently becomes a float; a `timezone`-naive datetime silently gets wrong TZ).
- Localised fields (`name_i18n`) need locale resolution logic at the mapping layer, not a property lookup.
- Poor mypy visibility.

Hand-written mappers are boring code, which is exactly right for a serialisation layer: code that compiles strictly, fails loudly, and never surprises.

### Validators on RequestDTOs only

Business invariants (`start_at < end_at`, service/trainer consistency, availability) live on domain models. Surface-level input validation (non-negative integer, email format, max length) lives on RequestDTOs as Pydantic validators.

Wrong:

- Placing a `@validator("email")` on the domain `User` model — domain code should trust its inputs; validation is the API-layer boundary's job.
- Placing a `@validator("start_at")` on `BookingCreateRequestV1` checking that the trainer is available — that's a business invariant requiring DB access, not a wire-format check.

Right:

- `BookingCreateRequestV1` has a Pydantic validator ensuring `start_at < end_at` (wire-level consistency).
- The domain service's `Booking.create()` rejects overlapping bookings via the exclusion constraint ([ADR-0004](0004-booking-conflict-detection.md)) and checks trainer availability — that's the business layer.

### Pydantic strict mode

All DTOs declare `model_config = ConfigDict(strict=True, extra="forbid")`:

- `strict=True` rejects silent type coercion (string `"42"` is not an int).
- `extra="forbid"` rejects unknown fields, which catches client typos and prevents accidentally-accepted deprecated inputs.

`from_attributes` (ORM mode) is **not** enabled on response DTOs — mapping is explicit per the rule above.

### Shared DTOs across services: forbidden

`sportlegion_booking`, `sportlegion_bot`, `sportlegion_ai` each have their own DTOs. A shared `common` module of DTOs between services is explicitly forbidden: it creates a silent deploy-time coupling that contradicts [ADR-0002](0002-service-boundaries.md).

When the bot calls the booking service, it sends JSON matching the booking service's public API (the v1 DTO schema) and parses the response. The bot's internal DTO class for that call is *its own*, typed after the API contract but maintained independently. If the booking v1 contract changes, the bot's DTO is updated in the bot repo — not via a shared-library version bump.

### Structured output from LLMs uses Response DTOs

[ADR-0025](0025-structured-output-default.md) mandates `with_structured_output(PydanticSchema)` for LLM calls that produce consumable results. The Pydantic schema used there is a **response DTO**, not a separate "LLM output schema" class. Same typed contract, one place of truth.

### Observability

- `api_dto_validation_error_total{endpoint, field}` — when a request DTO fails Pydantic validation, count by field. A spike on one field indicates a client-side contract misunderstanding.
- `api_response_serialisation_duration_seconds{endpoint}` — histogram. Abnormally slow serialisation points at mis-sized DTOs (e.g., returning a full catalogue on a detail endpoint).

## Consequences

**Easier:**

- API evolution is safe — v1 stays v1 regardless of domain-model change.
- Mapping is readable; what goes in a response is visible in one function.
- Schema-only tooling (OpenAPI generation, Schemathesis contract tests per [ROADMAP](../ROADMAP.md) Phase 3) sees clean DTO classes, not ORM garbage.
- Localised response fields (`i18n` maps resolved to user locale) have a natural home — the mapper.

**Harder:**

- Every field added to a domain model that should be visible requires a mapper update. Easy to forget; CI linting (`mypy --strict` on mappers) catches "field exists but not referenced" for Optional domain-model fields that should be propagating.
- More code. The trade-off is intentional — boring code in the DTO layer beats clever code that surprises.
- Developers used to "just return the ORM object" will initially find the explicit mapping tedious. Code review enforces it.

## Alternatives considered

### Use the domain model as the wire format (Pydantic + SQLAlchemy via `from_attributes`)

Fastest to prototype. Maximum coupling. First breaking change after the first external client integrates becomes a crisis. Rejected.

### Shared DTO library across services

Cheaper in the short term (no duplication). Creates deploy-time coupling between services, which contradicts [ADR-0002](0002-service-boundaries.md) and turns service-independent deployment into a coordinated release. Rejected.

### Auto-mapping via a library (`pydantic-factories`, `mapper`, manually copying fields in `**dict(orm_obj)`)

Less code per mapper, silent bugs on type mismatches, no line-by-line visibility for code review. The explicit mapping is small — ~15-30 lines per entity — and the explicitness is worth the volume.

### Skip the DTO layer in favour of "just Pydantic everywhere"

The temptation that creates the failure mode this ADR is written against. Rejected with prejudice.
