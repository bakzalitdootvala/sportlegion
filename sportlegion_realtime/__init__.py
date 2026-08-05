"""Realtime fan-out service for SportLegion.

Dedicated service per :doc:`ADR-0071 <../docs/adr/0071-service-decomposition-nine-services>`
hosting WebSocket and Server-Sent Events delivery for live availability,
live class rosters, and live admin dashboards. Long-lived connections are
intentionally separated from request/response services so connection-lifetime
state does not contaminate stateless workers.

Subscribes to ``booking.events``, ``service.events``, ``class.events`` from
RabbitMQ per :doc:`ADR-0078 <../docs/adr/0078-inter-service-event-taxonomy>`,
fans out to connected clients via Redis pub/sub. Initial state on connect is
fetched from ``sportlegion_booking`` over HTTP with a service-identity JWT
per :doc:`ADR-0080 <../docs/adr/0080-service-to-service-auth>`.

Default storage is Redis-only; an optional ``sportlegion_realtime_db``
materialises only if a persistent connection-registry proves necessary.
"""

__version__ = "0.0.1"
