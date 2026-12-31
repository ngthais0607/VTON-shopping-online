from decimal import ROUND_HALF_UP, Decimal


def to_vnd_amount(value: Decimal | float | int | str) -> int:
    """Whole đồng: VND has no smaller unit, but a stored total may carry decimals."""
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
