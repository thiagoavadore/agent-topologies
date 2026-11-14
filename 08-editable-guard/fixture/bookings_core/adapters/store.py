class InMemoryStore:
    def __init__(self) -> None:
        self._rows: dict[str, dict] = {}

    def get(self, booking_id: str) -> dict | None:
        return self._rows.get(booking_id)

    def save(self, booking: dict) -> None:
        self._rows[booking["id"]] = dict(booking)
