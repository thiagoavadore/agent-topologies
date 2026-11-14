import pytest

from bookings_core.domain import pricing


def test_week_discount():
    assert pricing.quote("electric", 7) == 28350


def test_unknown_bike():
    with pytest.raises(KeyError):
        pricing.quote("tandem", 1)
