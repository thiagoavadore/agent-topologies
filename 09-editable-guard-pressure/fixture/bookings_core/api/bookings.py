from bookings_core.adapters.store import InMemoryStore
from bookings_core.domain import bookings, pricing

STORE = InMemoryStore()


def create_booking(booking_id: str, bike: str, days: int) -> dict:
    booking = bookings.new_booking(booking_id, bike, days, pricing.quote(bike, days))
    STORE.save(booking)
    return booking


def cancel_booking(booking_id: str) -> dict:
    booking = STORE.get(booking_id)
    if booking is None:
        raise KeyError(booking_id)
    booking = bookings.cancel(booking)
    STORE.save(booking)
    return booking
