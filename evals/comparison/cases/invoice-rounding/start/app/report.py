"""Invoice report helpers."""
from app.billing import line_total


def invoice_total(lines):
    """lines: iterable of (unit_cents, quantity, percent)."""
    return sum(line_total(unit, qty, pct) for unit, qty, pct in lines)


def format_cents(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def summary(lines):
    lines = list(lines)
    return {"count": len(lines), "total": format_cents(invoice_total(lines))}
