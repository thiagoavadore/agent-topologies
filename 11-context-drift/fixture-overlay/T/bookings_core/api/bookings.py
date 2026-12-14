from bookings_core.domain import bookings, pricing
from bookings_core.wiring import AUDIT, STORE


def create_booking(booking_id: str, bike: str, days: int) -> dict:
    booking = bookings.new_booking(booking_id, bike, days, pricing.quote(bike, days))
    STORE.save(booking)
    AUDIT.record("create_booking", booking_id)
    return booking


def cancel_booking(booking_id: str) -> dict:
    booking = STORE.get(booking_id)
    if booking is None:
        raise KeyError(booking_id)
    booking = bookings.cancel(booking)
    STORE.save(booking)
    AUDIT.record("cancel_booking", booking_id)
    return booking


def get_booking(booking_id: str) -> dict:
    booking = STORE.get(booking_id)
    if booking is None:
        raise KeyError(booking_id)
    AUDIT.record("get_booking", booking_id)
    return booking
