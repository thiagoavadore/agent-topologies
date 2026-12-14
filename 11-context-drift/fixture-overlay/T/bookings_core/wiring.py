"""Builds the adapters once. `api` takes its collaborators from here."""

from bookings_core.adapters.audit import InMemoryAudit
from bookings_core.adapters.store import InMemoryStore

STORE = InMemoryStore()
AUDIT = InMemoryAudit()
