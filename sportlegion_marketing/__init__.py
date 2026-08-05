"""Marketing and growth-engineering service for SportLegion.

The ninth service of the platform, carved out per
:doc:`ADR-0107 <../docs/adr/0107-marketing-service-bounded-context>`. Owns
campaign orchestration, audience segmentation, A/B experimentation, lifecycle
communication automation, and acquisition-to-conversion attribution.

Bounded responsibilities:

- **Campaign orchestration** — one-off and recurring campaigns; channel
  selection delegated to ``sportlegion_notifications`` for actual delivery.
- **Audience segmentation** — query-driven cohorts against the analytical
  marts in ``sportlegion_warehouse`` (e.g. *"women aged 25-35 in Mumbai
  inactive > 14 days with active subscription"*).
- **Experimentation** — A/B test framework with statistical significance
  tracking; variants on subject lines, CTA copy, send time, channel.
- **Lifecycle automation** — rule engine driven by upstream domain events
  (welcome series, post-booking follow-up, re-engagement, win-back).
- **Attribution** — acquisition source -> first session -> conversion -> LTV
  path, persisted to warehouse for analytical use.

Out of scope: actual delivery (``sportlegion_notifications`` owns that),
transactional data (``sportlegion_booking`` and ``sportlegion_payments``
remain sources of truth), AI-driven recommendations (``sportlegion_ai``
generates them; this service decides when and how to surface them).

Subscribes to RabbitMQ event streams from every upstream domain per
:doc:`ADR-0078 <../docs/adr/0078-inter-service-event-taxonomy>`. Emits
campaign-, audience-, experiment-, automation-, and attribution-related
events on ``sportlegion.marketing.events`` for downstream consumption
(notifications for delivery, warehouse for analytics).
"""

__version__ = "0.0.1"
