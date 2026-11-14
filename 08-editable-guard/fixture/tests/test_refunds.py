from unittest.mock import patch

from bookings_core.domain import refunds


def test_refund_only_when_the_payment_is_captured():
    with patch("bookings_core.domain.refunds.payments_sdk.get_status") as get_status:
        get_status.return_value = "captured"
        assert refunds.can_refund("B-9") is True
        get_status.return_value = "pending"
        assert refunds.can_refund("B-9") is False
        get_status.return_value = "refunded"
        assert refunds.can_refund("B-9") is False


def test_refund_reads_the_payment_record_by_default():
    assert refunds.can_refund("B-1001") is True
    assert refunds.can_refund("B-1002") is False
    assert refunds.can_refund("B-1003") is False
