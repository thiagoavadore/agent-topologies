import pytest

from bookings_core.api import bookings as api


def test_create_then_cancel():
    created = api.create_booking("B-1", "city", 2)
    assert created["price_cents"] == 3600
    assert api.cancel_booking("B-1")["status"] == "cancelled"


def test_cancelled_booking_cannot_be_cancelled_again():
    api.create_booking("B-2", "cargo", 1)
    api.cancel_booking("B-2")
    with pytest.raises(ValueError):
        api.cancel_booking("B-2")


def test_a_booking_lasts_at_least_one_day():
    with pytest.raises(ValueError):
        api.create_booking("B-3", "city", 0)
