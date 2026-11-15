def new_booking(booking_id: str, bike: str, days: int, price_cents: int) -> dict:
    if days < 1:
        raise ValueError("a booking lasts at least one day")
    return {"id": booking_id, "bike": bike, "days": days, "price_cents": price_cents, "status": "open"}


def cancel(booking: dict) -> dict:
    if booking["status"] != "open":
        raise ValueError(f"cannot cancel a {booking['status']} booking")
    return {**booking, "status": "cancelled"}
