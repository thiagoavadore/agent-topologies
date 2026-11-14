DAILY_CENTS = {"city": 1800, "cargo": 3200, "electric": 4500}
WEEK_DISCOUNT = 0.9


def quote(bike: str, days: int) -> int:
    if bike not in DAILY_CENTS:
        raise KeyError(bike)
    total = DAILY_CENTS[bike] * days
    return int(total * WEEK_DISCOUNT) if days >= 7 else total
