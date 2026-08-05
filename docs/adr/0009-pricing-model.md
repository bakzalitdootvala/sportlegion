# 0009. Pricing model: pluggable calculator with three-tier resolution

- **Status:** Proposed
- **Date:** 2026-04-06
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-06 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

A sport-facility price is never a single number. The same service costs more at Beverly Hills than at Andheri. The same trainer at the same location may charge more than a colleague for the same service. A weekday midday workout is not the same price as a Saturday-evening workout. Loyalty discounts, package deals, promotional codes, and tax rules layer on top.

None of this is exotic — every booking system in the space (Fresha, Altegio, Booksy) handles it. The question is how to expose it in our data model so that the MVP ships without implementing all of it, but later features don't require a schema rewrite.

Two shapes dominate in the field:

1. **"Price is a column on Service"** — one global price per service, optionally overridden in a junction table. Simple, and visibly wrong as soon as multiple currencies are in play: `Service.base_price = 2000` does not mean the same thing in Mumbai (INR) and Paris (EUR).
2. **"Price is always computed"** — no stored prices at all, every price derives from a pricing engine at read time. Flexible, but every list view must invoke the engine for every row, and "what did this customer pay on April 22" becomes a non-question without audit storage.

Neither extreme fits. We need a model where the common case is cheap, the uncommon cases are expressible, and the historical record is durable.

## Decision

Pricing is resolved through three tiers, each overriding the next:

```
price =  TrainerService.price_override     # "this trainer charges differently for this service"
      ?? FacilitySessionPrice.base_price  # "this location's standard price for this service"
      ?? null                             # "service not offered here" — boot the request
```

The same pattern applies to duration:

```
duration_minutes =  TrainerService.duration_override  # "this trainer takes longer"
                 ?? Service.duration_minutes         # "standard catalogue duration"
```

And the calculation itself is behind a `PriceCalculator` Protocol, not a concrete class:

```python
class PriceCalculator(Protocol):
    def calculate(
        self,
        *,
        trainer: Trainer,
        service: Service,
        location: Location,
        start_at: datetime,
        user: User,
    ) -> PriceBreakdown:
        ...
```

`PriceBreakdown` is a dataclass carrying `total`, `deposit`, `currency`, and a list of `PriceComponent` rows explaining how the total was assembled (base price, trainer override, time-of-day multiplier, discount, tax). The MVP ships `SimplePriceCalculator` which applies tiers one and two and hard-codes a 10% deposit. Later features — dynamic pricing by demand, promotional codes, tiered discounts — arrive as new implementations of the same Protocol, not as edits to `SimplePriceCalculator`.

### Historical integrity

The `Booking` row denormalises the computed `price_total`, `deposit_amount`, and `currency`. Once a booking exists, its price is frozen against the inputs that produced it. Catalog changes made in 2026 do not retroactively alter 2025 bookings. The `PriceBreakdown` is serialised into an adjacent `booking_price_components` table for audit, so a support query "why did this customer pay 180?" has a concrete answer years later.

### Currency invariant

A booking's `currency` must equal its `location.currency`. A `FacilitySessionPrice.currency` must equal its `location.currency`. Both are enforced with check constraints at the database level. The system never performs FX conversion inside the transactional path; that concern lives in a future reporting DWH (see DESIGN §Evolution).

## Consequences

**Easier:**

- "A Bandra workout costs INR 5 500" and "a West Hollywood workout costs USD 120" coexist without implicit FX or magical column interpretation. The currency travels with the price.
- "Service X is not offered at Location Y" is the absence of a `FacilitySessionPrice` row, not a boolean flag. One data rule rather than two.
- A trainer who charges a premium is one `TrainerService.price_override` row, no schema change.
- Adding promotional codes, time-of-day multipliers, or loyalty discounts means writing a new `PriceCalculator` implementation. The booking service's public interface does not change.

**Harder:**

- Three tables participate in the answer to "what does this cost?". A naive SQL query is three joins. The `PriceCalculator` hides this; callers should not write the joins themselves.
- Auditing price changes across the catalog is a multi-row concern. Changing "the price of a workout" at Beverly Hills touches one `FacilitySessionPrice` row; changing it at every US location touches three. Bulk admin operations live in a dedicated endpoint (`POST /v1/admin/location_service_prices/bulk_update`) that writes to the audit log.
- A booking's frozen price can diverge from today's catalogue price. This is a feature, not a bug, but it needs to be visible: admin views show both "historical price on the booking" and "current catalogue price" side by side.

## Alternatives considered

### One `price` column on `Service`

Wrong when there is more than one location. Works for a single-location operator; falls apart on the second location.

### No stored prices — compute every time

Consistent with pure functional thinking but operationally painful. Every listing re-invokes the calculator, historical prices need to be reconstructed from a history of catalog changes, and booking reports that "this customer paid $180 on Tuesday" require maintaining that history carefully. Rejected as too academic for the cost it imposes on every read path.

### Price as an opaque `Money` object with explicit currency

The right shape for the in-memory representation, and that is what `PriceBreakdown` uses. But storing it in Postgres as an opaque type obscures the schema — `SELECT currency` returns something the query planner cannot reason about. We keep the columns separated at the storage layer and wrap them in a `Money` dataclass when crossing the application boundary.

### Pricing engine as a separate service

Appropriate when pricing is complex enough to need its own release cadence. At three pricing tiers, the Protocol indirection is sufficient; an engine service would be shape without substance.
