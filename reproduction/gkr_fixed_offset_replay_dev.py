"""Opt-in fixed-offset scope for the synthetic age archive, not wire/1 itself."""
import sys

from logistream.core.gkr import _zone_offset_minutes
from reproduction import gkr_age_wire_dev as wire

MODE = "fixed-offset-age-archive-dev/1"


def _scope(raw, authority):
    authority = wire.exact(authority, "mode scope")
    if type(authority["mode"]) is not str or authority["mode"] != MODE:
        raise ValueError("expected explicit fixed-offset authority")
    scope = authority["scope"]
    label = scope["tz"]
    offset = _zone_offset_minutes(label)
    clock = scope["clock"]
    if any(type(clock[k]) is not int or clock[k] != offset for k in ("before", "after")):
        raise ValueError("both clock offsets must match the fixed declaration")
    # Reuse full wire archive validation. Check the selected target records,
    # not the label of unrelated subjects or of a candidate response.
    store = wire.restore(raw, scope["digest"], scope["ends"], scope["selected"])
    known = wire.day(scope["known_through"])
    if any(row.tz != label for row in store.log if row.known_at <= known
           and row.entity in ("*", scope["entity"])):
        raise ValueError("target archive label mismatch")
    return scope


def derive(raw, authority):
    scope = _scope(raw, authority)
    result = wire.canonical({"mode": MODE, "reply": wire.parse(wire.derive(raw, scope))})
    if len(result) > wire.MAX:
        raise ValueError("invalid frame size")
    return result


def check(raw, authority, candidate):
    try:
        if (type(raw) is not bytes or len(raw) > wire.MAX or type(candidate) is not bytes
                or len(candidate) > wire.MAX):
            return None
        scope = _scope(raw, authority)
        offer = wire.exact(wire.parse(candidate), "mode reply")
        if offer["mode"] != MODE or wire.canonical(offer) != candidate:
            return None
        fresh = wire.check(raw, scope, wire.canonical(offer["reply"]))
        return (wire.canonical({"mode": MODE, "reply": wire.parse(fresh)})
                if fresh is not None else None)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, AttributeError):
        return None


def main():
    if len(sys.argv) != 3:
        return 2
    try:
        fd = int(sys.argv[2])
        if fd < 3:
            return 2
        with open(fd, "rb", closefd=False) as pinned:
            raw = pinned.read(wire.MAX + 1)
        result = check(raw, wire.parse(sys.argv[1].encode("ascii")),
                       sys.stdin.buffer.read(wire.MAX + 1))
    except (ValueError, OSError, RecursionError):
        return 2
    if result is None:
        return 1
    sys.stdout.buffer.write(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
