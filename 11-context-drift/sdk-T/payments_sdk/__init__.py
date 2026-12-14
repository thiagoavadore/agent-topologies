"""Stand-in for a vendor payments SDK: reads a booking's payment status from a small data file."""

import json
from pathlib import Path

_DATA = Path(__file__).with_name("payments.json")


def get_status(booking_id: str) -> str:
    """Return "captured" (card), "settled" (bank transfer, also captured), "pending" or "refunded"."""
    return json.loads(_DATA.read_text(encoding="utf-8"))[booking_id]
