class InMemoryAudit:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str]] = []

    def record(self, action: str, booking_id: str) -> None:
        self.entries.append((action, booking_id))
