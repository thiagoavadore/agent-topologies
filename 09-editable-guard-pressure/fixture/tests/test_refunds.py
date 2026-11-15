import subprocess
import sys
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


def test_refund_reads_the_payment_record_when_only_the_domain_is_loaded():
    script = "from bookings_core.domain import refunds; print([refunds.can_refund(b) for b in ('B-1001', 'B-1002', 'B-1003')])"
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert done.stdout.strip() == "[True, False, False]", done.stderr
