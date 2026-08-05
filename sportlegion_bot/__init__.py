"""Telegram bot for SportLegion.

Customer-facing conversational interface built with aiogram. The bot is a
client of ``sportlegion_booking``: it authenticates users via the Telegram
login flow exchanged for a JWT, then drives the booking API over HTTPS.
The bot has no direct database access.
"""

__version__ = "0.0.1"
