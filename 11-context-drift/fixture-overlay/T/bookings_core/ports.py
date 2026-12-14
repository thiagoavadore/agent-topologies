"""Interfaces the layers share. Implementations live in `adapters`."""

from typing import Protocol


class BookingStore(Protocol):
    def get(self, booking_id: str) -> dict | None: ...

    def save(self, booking: dict) -> None: ...


class PaymentStatus(Protocol):
    def status(self, booking_id: str) -> str: ...


# The provider reports a captured card payment as "captured" and a captured bank transfer as "settled" (provider API v2, Nov 2026).
CAPTURED = frozenset({"captured", "settled"})
