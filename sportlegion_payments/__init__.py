"""Payment-provider integration service for SportLegion.

Carved out from ``sportlegion_booking`` per
:doc:`ADR-0071 <../docs/adr/0071-service-decomposition-nine-services>` to keep
PCI-DSS-relevant code in a smaller compliance scope. Owns the PaymentIntent
lifecycle, webhook idempotency, and subscription reconciliation against
Stripe (EU + US, with SEPA Direct Debit across the three EU locations) /
Razorpay (IN primary) / Cashfree (IN secondary) providers (per
:doc:`ADR-0015 <../docs/adr/0015-payment-provider-abstraction>` and
:doc:`ADR-0068 <../docs/adr/0068-subscription-billing>`).

Communicates with the booking service over HTTP with a service-identity JWT
per :doc:`ADR-0080 <../docs/adr/0080-service-to-service-auth>`; emits
``payment.events`` and ``subscription.events`` to RabbitMQ per
:doc:`ADR-0078 <../docs/adr/0078-inter-service-event-taxonomy>`.
"""

__version__ = "0.0.1"
