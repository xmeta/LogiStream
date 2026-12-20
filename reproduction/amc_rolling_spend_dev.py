"""Synthetic caller-side rolling spend for the existing dispatch preflight."""
from logistream.core.amc import Usage


def rolling_spent(charges, *, now, window):
    """Aggregate trusted charges on (now - window, now]; do not charge anything."""
    if type(now) is not int or now < 0 or type(window) is not int or window < 1:
        raise ValueError("invalid synthetic clock or window")
    if type(charges) is not tuple:
        raise ValueError("expected a frozen charge tuple")
    steps = bytes_used = items = 0
    for row in charges:
        if type(row) is not tuple or len(row) != 2:
            raise ValueError("invalid charge row")
        tick, usage = row
        if type(tick) is not int or not 0 <= tick <= now or type(usage) is not Usage:
            raise ValueError("invalid charge tick or usage")
        if now - window < tick:
            steps += usage.steps
            bytes_used += usage.bytes
            items += usage.items
    # Constructor rejects an unrepresentable sum; do not saturate it.
    return Usage(steps, bytes_used, items)
