"""Billing helpers. Amounts are integer cents."""


def apply_discount(cents, percent):
    """Return the amount in cents after a whole-number percent discount (half a cent rounds up)."""
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    return (cents * (100 - percent) + 50) // 100


def line_total(unit_cents, quantity, percent=0):
    """Total of one invoice line, in cents."""
    return apply_discount(unit_cents * quantity, percent)


def split_evenly(cents, parts):
    """Split cents into parts; the first (cents % parts) parts get one extra cent."""
    base, extra = divmod(cents, parts)
    return [base + 1 if i < extra else base for i in range(parts)]
