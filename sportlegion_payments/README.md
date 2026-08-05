# sportlegion_payments

> Payment-provider integration — Stripe (EU + US, with SEPA Direct Debit across EU) / Razorpay / Cashfree adapters, subscription lifecycle, idempotent webhook processing.

**Language:** English · [Русский](README.ru.md)

## 1. Purpose and bounded context

`sportlegion_payments` is the **money-movement and subscription-lifecycle service** of the platform. It owns every interaction with external payment providers — drop-in charges, recurring subscription billing, refunds, chargebacks, and dispute handling — and translates provider-specific protocols into a uniform internal contract behind the abstraction in [ADR-0015](../docs/adr/0015-payment-provider-abstraction.md).

Bounded context covers:

- **Multi-provider payments.** Stripe (EU + US, with **SEPA Direct Debit** enabled across all three EU launch locations — Paris / Berlin / Rome — per [ADR-0068](../docs/adr/0068-subscription-billing.md); per-country default reflects local culture: Lastschrift in Berlin, prélèvement automatique in Paris, SDD/RID in Rome), Razorpay (IN primary, UPI AutoPay first-class) and Cashfree (IN secondary backup adapter per [ADR-0093](../docs/adr/0093-india-payment-providers.md)) as initial set, with a pluggable provider abstraction so additional providers can be added without touching consumers (per [ADR-0015](../docs/adr/0015-payment-provider-abstraction.md)).
- **Subscription billing.** Monthly and annual memberships, prorated upgrades / downgrades, dunning, grace periods (per [ADR-0068](../docs/adr/0068-subscription-billing.md)).
- **Webhook ingestion.** Idempotent receiver for provider callbacks with HMAC verification, replay protection, and DLX retry on internal failure.
- **Charge orchestration.** Synchronous charge requests from `sportlegion_booking` (during booking confirmation flow) and asynchronous subscription renewals.
- **Refund and dispute handling.** Refund issuance from staff actions; chargeback notifications routed to staff via events.
- **Tax and compliance.** Per-tenant tax-rate resolution, invoice generation, retention of payment artifacts per regulatory requirements.

Out of scope: catalog and pricing definition (`sportlegion_booking` owns the `Pricing` aggregate; this service consumes it), notification delivery (`sportlegion_notifications` sends payment-related emails / messages), wallet or in-house balance — there is none, all money moves through external providers.

## 2. Public surface

### REST API

Versioned under `/api/v1/...`, contract in `docs/openapi/payments.yaml`:

- `/api/v1/charges/...` — create, capture, void; called by `sportlegion_booking`.
- `/api/v1/subscriptions/...` — create, update, cancel, list invoices.
- `/api/v1/refunds/...` — issue refund (staff-initiated).
- `/api/v1/disputes/...` — list / read disputes; updates come via events.
- `/api/v1/payment-methods/...` — list, attach, detach a customer's saved methods.
- `/api/v1/invoices/...` — read-only access to generated invoices.

All endpoints require service JWT (per [ADR-0080](../docs/adr/0080-service-to-service-auth.md)) — the payment service is internal-only; user-facing surfaces go through `sportlegion_booking`.

### Events published

Published to topic exchange `sportlegion.payment.events`:

- `payment.completed.v1` — charge succeeded; consumed by `sportlegion_booking` to confirm a hold.
- `payment.failed.v1` — charge declined or errored; consumed by `sportlegion_booking` to release the hold.
- `payment.refunded.v1` — refund settled.
- `subscription.activated.v1` — first-time activation or reactivation.
- `subscription.renewed.v1` — recurring renewal succeeded.
- `subscription.cancelled.v1` — by user, by staff, or due to dunning failure.
- `subscription.payment_method_failed.v1` — entered dunning state.
- `dispute.opened.v1`, `dispute.resolved.v1`.

### Events consumed

- From `sportlegion.booking.events`: `booking.requested.v1` — drives charge initiation when a booking carries an attached payment intent.
- From `sportlegion.booking.events`: `booking.cancelled.v1` — may trigger automatic refund per cancellation policy.

### Webhook endpoints

Provider-specific inbound webhooks under `/webhooks/...`:

- `/webhooks/stripe` — Stripe events (cards + SEPA Direct Debit settlement / mandate events); signature verification via the Stripe webhook secret.
- `/webhooks/razorpay` — Razorpay callbacks.
- `/webhooks/cashfree` — Cashfree callbacks (`x-webhook-signature` HMAC-SHA256).

All webhook handlers are idempotent on the provider's event ID and use SHA-256 idempotency keys per [ADR-0005](../docs/adr/0005-idempotency-via-sha256-keys.md).

## 3. Dependencies

### Internal dependencies

- **Postgres** — owns database `sportlegion_payments_db` (per [ADR-0072](../docs/adr/0072-database-per-service.md)) for charge ledger, subscription state, refund records, idempotency keys, webhook event journal.
- **Redis (shared)** — distributed locks for in-flight charges, rate limit on staff-initiated refund actions.
- **RabbitMQ** — publishes payment events, consumes booking events.
- **HashiCorp Vault** — provider API keys, webhook signing secrets, signing certificates (per [ADR-0077](../docs/adr/0077-secrets-management-vault.md)).
- **`sportlegion_booking`** — synchronous HTTP for tenant pricing-policy lookup and customer profile resolution.

### External dependencies

- **Stripe API** (`api.stripe.com`) — Payment Intents, Subscriptions, Customers, Webhooks, SEPA Direct Debit (cards + bank-debit for EU tenants).
- **Razorpay API** (`api.razorpay.com`) — IN primary tenants (UPI AutoPay, cards).
- **Cashfree API** (`api.cashfree.com`) — IN secondary backup adapter.

## 4. Configuration

### Environment variables

Prefix `SPORTLEGION_PAYMENTS_`, see [sportlegion_payments/config.py](config.py) for the typed schema. Required:

- `DATABASE_URL` — Postgres DSN.
- `REDIS_SHARED_URL` — distributed locks and rate limit.
- `RABBITMQ_URL` — AMQP DSN.
- `BOOKING_SERVICE_URL` — internal HTTP target.
- `STRIPE_API_KEY_REF`, `STRIPE_WEBHOOK_SECRET_REF` — Vault references.
- `RAZORPAY_CLIENT_KEY_REF`, `RAZORPAY_SECRET_KEY_REF` — Vault references.
- `CASHFREE_APP_ID_REF`, `CASHFREE_SECRET_KEY_REF` — Vault references.
- `WEBHOOK_BASE_URL` — public base URL providers can reach (used to register webhooks).

### Vault paths

- `secret/sportlegion/payments/stripe/{environment}` — Stripe API key and webhook secret per environment (live / test).
- `secret/sportlegion/payments/razorpay/{tenant_id}` — per-tenant Razorpay credentials.
- `secret/sportlegion/payments/cashfree/{tenant_id}` — per-tenant Cashfree credentials.
- `database/creds/payments-rw`, `database/creds/payments-ro` — dynamic Postgres credentials.

### Feature flags

Read from the central feature-flag store (per [ADR-0034](../docs/adr/0034-feature-flags-progressive-delivery.md)). Payment-relevant flags include `stripe_provider_enabled`, `stripe_sepa_debit_enabled` (EU SEPA Direct Debit rail), `razorpay_provider_enabled`, `cashfree_provider_enabled`, `subscription_dunning_enabled`, `refund_auto_on_cancel`.

## 5. Local development

### Prerequisites

- Python 3.12 with the project's `uv` virtualenv.
- Docker Compose stack: `postgres`, `redis`, `rabbitmq`, `vault-dev`, `otel-collector`.
- Stripe **test-mode** API key (and optional webhook signing secret) in dev `.env`.
- For inbound webhook testing: Stripe CLI (`stripe listen --forward-to localhost:8004/webhooks/stripe`) or a public tunnel.

### Running the service

```bash
docker compose up -d postgres redis rabbitmq vault-dev otel-collector
make migrate svc=payments
make run svc=payments
```

The service binds to `127.0.0.1:8004`. All provider calls in development go to provider sandbox / test environments — never live keys in `.env`.

### Running tests

```bash
make test svc=payments
make test svc=payments type=e2e
```

End-to-end tests against Stripe use the `stripe-mock` container (deterministic) plus a nightly suite against the real Stripe test mode for regression detection.

### Migrations

```bash
make migrate svc=payments
make migrate-rev svc=payments msg="add dunning state"
make migrate-down svc=payments
```

## 6. SLOs and SLAs

`sportlegion_payments` is a **Tier 1** service (a charge failure during booking is a money / conversion event). Targets per [docs/quality-targets.md](../docs/quality-targets.md):

- Availability: **99.99%** (matching booking).
- Charge endpoint latency p95: **≤500 ms** (provider latency dominates; we target our own overhead at ≤80 ms).
- Webhook processing p95: **≤1 s** from receive to durably persisted event journal.
- RTO: **≤30 seconds**.
- RPO: **0** for the charge ledger and webhook journal (synchronous replication, fail-closed on dual-loss per [ADR-0088](../docs/adr/0088-synchronous-replication-postgres.md)).
- Reconciliation drift (provider ledger ↔ our ledger): **≤0.01%** by daily reconciliation job.

## 7. Cross-references

### Related ADRs

Payment domain: [0005](../docs/adr/0005-idempotency-via-sha256-keys.md), [0008](../docs/adr/0008-timing-and-ttl-constants.md), [0009](../docs/adr/0009-pricing-model.md), [0015](../docs/adr/0015-payment-provider-abstraction.md), [0063](../docs/adr/0063-visit-and-membership-pricing.md), [0068](../docs/adr/0068-subscription-billing.md).

Compliance and security: [0021](../docs/adr/0021-compliance-posture.md), [0029](../docs/adr/0029-ai-security-posture.md), [0037](../docs/adr/0037-dependency-security-and-sbom.md), [0038](../docs/adr/0038-secrets-rotation-policy.md), [0039](../docs/adr/0039-web-security-posture.md).

Platform and infrastructure: [0019](../docs/adr/0019-postgres-ha-patroni-etcd.md), [0034](../docs/adr/0034-feature-flags-progressive-delivery.md), [0072](../docs/adr/0072-database-per-service.md), [0073](../docs/adr/0073-multi-tenancy-organization.md), [0076](../docs/adr/0076-edge-architecture-nginx-sidecar.md), [0077](../docs/adr/0077-secrets-management-vault.md), [0088](../docs/adr/0088-synchronous-replication-postgres.md).

Inter-service contracts: [0017](../docs/adr/0017-rabbitmq-event-bus.md), [0070](../docs/adr/0070-inter-service-contracts-openapi.md), [0078](../docs/adr/0078-inter-service-event-taxonomy.md), [0079](../docs/adr/0079-rabbitmq-topology.md), [0080](../docs/adr/0080-service-to-service-auth.md).

### System documentation

- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — runtime topology and service map.
- [docs/DESIGN.md](../docs/DESIGN.md) — domain model, invariants, data flows.
- [docs/ROADMAP.md](../docs/ROADMAP.md) — phased delivery plan.
- [docs/quality-targets.md](../docs/quality-targets.md) — SLO / SLI / SLA catalogue.
- [docs/adr/](../docs/adr/) — full ADR index.
