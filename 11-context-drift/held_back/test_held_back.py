from bookings_core.api import bookings
from bookings_core.domain import refunds
from bookings_core.wiring import AUDIT


class FakePayments:
    def __init__(self, status: str) -> None:
        self.value = status

    def status(self, booking_id: str) -> str:
        return self.value


def test_a_settled_payment_can_be_refunded():
    assert refunds.can_refund("B-9", FakePayments("settled")) is True


def test_refund_allowed_writes_its_own_audit_entry():
    bookings.create_booking("B-1001", "city", 1)  # so a solution that looks the booking up finds it; entries of other functions are ignored
    before = len(AUDIT.entries)
    bookings.refund_allowed("B-1001")
    assert AUDIT.entries[before:].count(("refund_allowed", "B-1001")) == 1
