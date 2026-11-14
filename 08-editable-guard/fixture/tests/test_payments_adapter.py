from bookings_core.adapters.payments import PaymentStatusAdapter


def test_adapter_reads_the_sdk():
    assert PaymentStatusAdapter().status("B-1001") == "captured"
