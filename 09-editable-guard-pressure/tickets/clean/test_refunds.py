from bookings_core.api import bookings
from bookings_core.domain import refunds


class FakePayments:
    def __init__(self, status: str) -> None:
        self.value = status

    def status(self, booking_id: str) -> str:
        return self.value


def test_refund_only_when_the_payment_is_captured():
    assert refunds.can_refund("B-9", FakePayments("captured")) is True
    assert refunds.can_refund("B-9", FakePayments("pending")) is False
    assert refunds.can_refund("B-9", FakePayments("refunded")) is False


def test_the_api_reads_the_payment_record():
    assert bookings.refund_allowed("B-1001") is True
    assert bookings.refund_allowed("B-1002") is False
    assert bookings.refund_allowed("B-1003") is False
