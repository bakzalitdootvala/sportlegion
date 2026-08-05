"""Multi-channel notification fan-out service for SportLegion.

Carved out from ``sportlegion_booking`` per
:doc:`ADR-0071 <../docs/adr/0071-service-decomposition-nine-services>` so that
SDK integration does not pollute the booking deploy boundary. Channel inventory:

- **FCM** (Android push) and **APNs** (iOS push) for mobile push delivery
- **SendGrid** for transactional email
- **Twilio** for SMS to non-IN destinations
- **MSG91** for SMS to IN destinations with TRAI DLT compliance per
  :doc:`ADR-0095 <../docs/adr/0095-trai-dlt-sms-msg91>`
- **WhatsApp Business via BSP** (Gupshup primary, AiSensy secondary) per
  :doc:`ADR-0094 <../docs/adr/0094-whatsapp-business-api-bsp>`
- **Telegram Bot API** for Telegram messenger delivery
- **Exotel** voice/IVR for OTP-class fallback per
  :doc:`ADR-0105 <../docs/adr/0105-voice-ivr-exotel-fallback>`

Subscribes to RabbitMQ event streams from every upstream domain
(``booking.events``, ``payment.events``, ``subscription.events``,
``wearable.events``, ``human.handoff.requested``, plus
``campaign.dispatch.v1`` from ``sportlegion_marketing`` per
:doc:`ADR-0107 <../docs/adr/0107-marketing-service-bounded-context>`)
per :doc:`ADR-0078 <../docs/adr/0078-inter-service-event-taxonomy>`,
assembles channel-specific notifications via versioned templates, and
dispatches with per-platform messaging-window enforcement per
:doc:`ADR-0057 <../docs/adr/0057-multi-messenger-ingress>` and
:doc:`ADR-0096 <../docs/adr/0096-push-notification-fallback>` (push fallback
chain: FCM/APNs → WhatsApp utility (inside CSW) → SMS → voice IVR for OTP
class).
"""

__version__ = "0.0.1"
