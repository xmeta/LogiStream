"""Fixed synthetic UTC transition table for the existing #87 wire derive."""
from datetime import timezone

from reproduction.gkr_age_wire_dev import MAX, canonical, derive, exact, instant, parse


def _utc(value):
    if type(value) is not str:
        raise ValueError("expected canonical UTC string")
    result = instant(value)
    if result.tzinfo is not timezone.utc or result.fold:
        raise ValueError("expected a UTC instant")
    return result


def _offset(value):
    if type(value) is not int or not -840 <= value <= 840:
        raise ValueError("unsupported offset")
    return value


def _select(table, at):
    t = exact(table, "region version start end initial changes")
    for label in (t["region"], t["version"]):
        if (type(label) is not str or not 1 <= len(label) <= 32
                or not label.isascii() or not label.isprintable() or not label.strip()):
            raise ValueError("invalid synthetic region or version")
    start, end = _utc(t["start"]), _utc(t["end"])
    if not start <= at < end:
        raise ValueError("instant outside table")
    changes = t["changes"]
    if type(changes) is not list or not 2 <= len(changes) <= 16:
        raise ValueError("expected a bounded multiple-switch table")
    previous, offset = start, _offset(t["initial"])
    for change in changes:
        if type(change) is not list or len(change) != 2:
            raise ValueError("expected a two-field transition")
        switch, value = _utc(change[0]), _offset(change[1])
        if not previous < switch < end:
            raise ValueError("unordered or invalid transition")
        if at >= switch:
            offset = value
        previous = switch
    return offset


def bind(raw, scope, table):
    """The trusted caller supplies the entire table independently of any claim."""
    try:
        s = exact(scope, "digest ends selected entity valid_utc known_through tz calendar leap budget")
        offset = _select(table, _utc(s["valid_utc"]))
        # Reuse #382's date conversion, raw-wire validation, and age binding.
        # The constant-offset inner request is not authority for this table.
        projected = dict(s, clock={"version": table["version"], "switch_utc": table["start"],
                                   "before": offset, "after": offset})
        fresh = parse(derive(raw, projected))
        result = canonical({"wire": "gkr-age-transition-table-dev/1", "table": table,
                            "offset_minutes": offset, "derived": fresh})
        return result if len(result) <= MAX else None
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return None


def check(raw, scope, table, candidate):
    if type(candidate) is not bytes or len(candidate) > MAX:
        return None
    current = bind(raw, scope, table)
    return current if current is not None and current == candidate else None
