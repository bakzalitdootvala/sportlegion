"""Transactional core of SportLegion.

Owns the booking state machine, appointment availability calculation, catalog
management, authentication, and payment orchestration. Exposed as a FastAPI
REST API consumed by the Telegram bot, and later by a web frontend.

See ``docs/adr/0001-record-architecture-decisions.md`` for the architecture
decision record convention used throughout the project.
"""

__version__ = "0.0.1"
