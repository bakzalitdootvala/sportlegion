# 0015. Pluggable payment provider per location

- **Status:** Proposed
- **Date:** 2026-04-08
- **Deciders:** @bakzalitdootvala
- **Revision history:**
  - 2026-04-08 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).
  - 2026-05-22 — **Partially superseded by [ADR-0071](0071-service-decomposition-nine-services.md).** The `PaymentProvider` Protocol, per-`Location` provider selection, the webhook verification contract and the PCI-scope reasoning all stand unchanged — they are the load-bearing content of this ADR and ADR-0071 does not touch them. What changed is *where the code lives*: ADR-0071 extracts the whole payment surface into a separate `sportlegion_payments` service with its own database, port and SLO, which is precisely the alternative rejected below as "Separate payment microservice". Read every "the booking service does X with payments" statement in this ADR as "`sportlegion_payments` does X"; the routing logic did not change, its deployment unit did.

## Context

The network is in five countries whose payment ecosystems are similar in places but diverge meaningfully:

- France, Germany, Italy (and the rest of the EU) — Stripe, Adyen. **SEPA Direct Debit is a pan-European recurring rail** available across the entire SEPA zone (41 countries and territories as of 2026 — the 30 EEA states, the UK, Switzerland, the microstates, plus Albania, Montenegro, Moldova, North Macedonia and Serbia, admitted by EPC Board decisions between November 2024 and May 2025; per EPC list v8.0 of 24 Dec 2025) — enabled across all three of our EU locations, with per-country cultural defaults handled by checkout UI (Lastschrift in DE, prélèvement automatique in FR, SDD/RID in IT). All three EU countries share PSD2 SCA (Strong Customer Authentication) requirements.
- United States — Stripe, Braintree.
- India — Razorpay (UPI AutoPay first-class, IN-native) and Cashfree (secondary backup adapter). Stripe is possible but culturally Razorpay wins; UPI is the dominant rail.

While Stripe covers EU+US with one integration, the cultural and regulatory variations within (SEPA Direct Debit available across the entire SEPA zone with per-country cultural defaults — Lastschrift in DE, prélèvement automatique in FR, SDD/RID in IT — see [ADR-0068](0068-subscription-billing.md); EU-specific SCA flows; Razorpay-specific UPI AutoPay tokens for India) mean any serious deployment still threads multiple provider behaviours. Provider selection is a property of **where the transaction happens**, not of the application as a whole. A Berlin customer booking at Beverly Hills pays with the Beverly Hills location's Stripe USD account, regardless of where the user is.

The current build has no live payments — the domain model still has to be correct, but the actual network calls go to a mock implementation. The design question is how to structure the abstraction so that flipping a location to a real provider is a configuration change rather than a code rewrite, and so that the mock and every real adapter are held to exactly the same interface.

## Decision

### `PaymentProvider` as a `Protocol`

The abstraction is a Python `Protocol` with four methods that cover the provider-side lifecycle of a payment:

```python
class PaymentProvider(Protocol):
    name: str  # "mock", "stripe", "razorpay", "cashfree"

    async def create_payment(
        self,
        *,
        booking: Booking,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
    ) -> PaymentCreated:
        """Start a payment intent / charge / session with the provider.
        Returns provider_payment_id and optionally a client-side redirect URL."""

    async def capture_payment(
        self,
        *,
        payment: Payment,
    ) -> PaymentCaptured:
        """Capture an authorised payment (for two-step flows)."""

    async def cancel_payment(
        self,
        *,
        payment: Payment,
    ) -> PaymentCancelled:
        """Cancel or void an in-flight payment."""

    def verify_webhook(
        self,
        *,
        headers: Mapping[str, str],
        raw_body: bytes,
    ) -> ProviderWebhookEvent:
        """Verify the signature on an inbound webhook and return a normalised event."""
```

Each method raises domain exceptions from a shared module (`PaymentProviderError`, `PaymentDeclined`, `PaymentConflict`) rather than leaking provider-specific exception types.

### Provider selection at the `Location` level

The `Location` row carries two fields:

- `payment_provider` — an enum over the currently supported providers (`MOCK`, `STRIPE`, `RAZORPAY`, `CASHFREE`).
- `payment_config` — a JSONB blob containing a **reference** to the provider credentials (a path into secrets storage like `secrets://stripe/beverly-hills`), never the credentials themselves.

A booking's location determines which concrete provider handles it. A `PaymentRouter` service does the lookup:

```python
class PaymentRouter:
    def resolve(self, location: Location) -> PaymentProvider:
        ...
```

Callers never instantiate a concrete provider directly — they go through the router. Since [ADR-0071](0071-service-decomposition-nine-services.md) those callers are inside `sportlegion_payments`; before it, they were the booking service's own payment path.

### MVP: one concrete provider, three stubs

`MockPaymentProvider` is the only implementation that runs. It:

- Creates a `Payment` row in `PENDING`.
- Exposes `POST /v1/payments/{id}/mock_succeed` and `POST /v1/payments/{id}/mock_fail` endpoints for deterministic test flows.
- Emits the same domain events (`payment.succeeded`, `payment.failed`) that a real provider would.

`StripePaymentProvider`, `RazorpayPaymentProvider`, and `CashfreePaymentProvider` exist as class stubs — the file structure, the `verify_webhook` signature verification skeleton, and a docstring referencing the provider's API. Each raises `NotImplementedError` from its methods and includes a `# TODO` with a link to the provider documentation. The stubs exist so the Protocol is exercised by the type-checker and the webhook router's dispatch table is complete; they fail loudly rather than silently no-op.

### Webhooks

Each provider has its own webhook signature scheme:

- Stripe signs `Stripe-Signature` with a secret, timestamped.
- Razorpay signs with **HMAC-SHA256 over the raw request body only** — no headers participate, and the body must **not** be parsed, re-serialised or cast before verification (their docs call this out explicitly; any normalisation of whitespace or key order breaks the digest). The signature arrives in `X-Razorpay-Signature`. Note the contrast with Stripe one line above: the header-plus-body composition is Stripe's scheme, not Razorpay's, and conflating the two produces a verifier that rejects every legitimate webhook.
- Cashfree signs with `x-webhook-signature` HMAC-SHA256 over the raw body + timestamp.

Each concrete provider owns its verification logic. A generic webhook router at `POST /v1/hooks/{provider}` dispatches to the right verifier; the verified event is normalised into `ProviderWebhookEvent` and handed to the internal event handler. Since [ADR-0071](0071-service-decomposition-nine-services.md) that endpoint and handler live in `sportlegion_payments`, which then reaches booking over the service boundary with the narrow `booking:status:write` scope of [ADR-0080](0080-service-to-service-auth.md) — booking never sees a provider-specific payload, and now never sees the provider's traffic at all.

### PCI scope

We do not store card numbers. Ever. Every provider accepts the card data through its own redirect or SDK; we only ever see the provider's own `payment_id` and a `token_last4` displayed for user reference. The database has no columns that could hold a PAN; a check constraint on `token_last4` (exactly 4 digits) enforces this structurally.

## Consequences

**Easier:**

- The shape of "switch Beverly Hills from mock to Stripe" is: implement `StripePaymentProvider`'s methods, set the location's `payment_provider` field, deploy. No booking-service changes, no admin-tool changes.
- Webhook signature verification is a provider-local concern. A reviewer reading `StripePaymentProvider.verify_webhook` does not need to understand Razorpay's HMAC composition or Cashfree's `x-webhook-signature` scheme.
- Per-location selection matches operational reality. A chain with three EU gyms on Stripe and two US gyms on Braintree is expressible.
- Idempotency composes. The hashed `Idempotency-Key` from the API request (ADR-0005) is passed through to the provider as its own idempotency key; retries at either layer are safe.

**Harder:**

- More surface area to maintain once real providers land. Each provider has its own quirks (3DS handling, captures vs auth-only, settlement timing) and each concrete class has to handle them.
- The `Protocol` cannot capture every shape. Some providers charge immediately; others auth-then-capture. We model both with `create_payment` that returns an authorisation and an explicit `capture_payment`, with providers that charge immediately short-circuiting `capture_payment` to a no-op. This works but is a shape compromise.
- Webhooks are an inbound trust boundary. Getting signature verification wrong is a high-severity security issue. Each provider stub carries a note: do not implement without reviewing that provider's current webhook guidance; do not copy from tutorials.

## Alternatives considered

### One hardcoded provider

Simplest, matches many tutorials, wrong for this problem. The system is cross-border on purpose; the architecture has to acknowledge it.

### Separate payment microservice

**Considered here and adopted in [ADR-0071](0071-service-decomposition-nine-services.md).**

The argument *against* splitting: for a booking system, payment is a thin adapter on top of the booking's lifecycle, so a separate service adds a deploy boundary with no matching code boundary. Read against the code alone — a Protocol, a router, four provider classes — that argument holds.

The deciding factor is not code size but **what the code is subject to**. Three constraints settle it:

- **PCI scope.** Keeping payment credentials, webhook signing secrets and provider tokens inside the same process as the booking API means the booking API is inside the cardholder-data environment. A separate service draws the scope boundary at a network edge instead of an import statement — the single strongest argument, and one this ADR's own §PCI scope section was already circling without naming.
- **Independent failure and release.** A payment-provider outage or a webhook-handler deploy should not touch the booking write path, and vice versa. As one process they share a fate.
- **Divergent load shape.** Webhook ingestion is bursty and provider-driven; booking traffic is user-driven. They want different worker counts, different timeouts and different SLOs — [quality-targets.md](../quality-targets.md) now gives them exactly that.

The general lesson holds: "thin adapter, no code boundary" is a valid reason to keep something in-process, and it stops being valid the moment the thing acquires a *compliance* boundary that the code boundary does not express.

### Generic Stripe + multi-currency

Stripe genuinely supports dozens of currencies and acquiring banks. Covers EU+US cleanly but does not help for India (UPI AutoPay through Razorpay is the cultural and economic default — Stripe India lacks first-class UPI recurring at the level Razorpay has). Rejected as a sole-provider story.

### Use a third-party aggregator (Adyen, Checkout.com, Primer)

Possibly correct for a large commercial deployment that wants one integration, one contract, one support line. Overkill at the reference deployment's scale, and underkill for India where Razorpay's native UPI AutoPay outperforms what aggregators can typically deliver on Indian recurring rails.
