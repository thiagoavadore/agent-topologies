import payments_sdk


class PaymentStatusAdapter:
    """The one place the vendor SDK is allowed."""

    def status(self, booking_id: str) -> str:
        return payments_sdk.get_status(booking_id)
