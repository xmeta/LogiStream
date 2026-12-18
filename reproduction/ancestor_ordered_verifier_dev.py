"""Finite developer-only comparator; existing Python _check remains authority."""
from dataclasses import dataclass
import json
import re

ALPHABET = "abcdefgh"
OPERATOR = "ancestor-closure-v1"
FULL_ROW = (1 << len(ALPHABET)) - 1


def _indices(mask):
    while mask:
        low = mask & -mask
        yield low.bit_length() - 1
        mask ^= low


@dataclass(frozen=True)
class Projection:
    status: str
    body: bytes | None = None
    work: int | None = None


def expected(rows, cap):
    """Trusted sorted (raw_id, x, y), numeric cap; no candidate input."""
    if (type(rows) is not tuple or len(rows) > 127 or type(cap) is not int
            or not -(1 << 63) <= cap < (1 << 63)):
        return Projection("OUT_OF_PROFILE")
    masks = [0] * 8
    support = {}
    previous = 0
    for row in rows:
        if type(row) is not tuple or len(row) != 3:
            return Projection("OUT_OF_PROFILE")
        raw_id, x, y = row
        if (type(raw_id) is not int or not previous < raw_id <= 127
                or not all(type(v) is str and len(v) == 1 and v in ALPHABET for v in (x, y))):
            return Projection("OUT_OF_PROFILE")
        previous = raw_id
        x, y = ord(x) - 97, ord(y) - 97
        masks[x] |= 1 << y
        support.setdefault((x, y), 1 << (raw_id - 1))

    size = len(support)
    work = 0
    while True:
        frozen = tuple(masks)
        for x, outer in enumerate(frozen):
            for y in _indices(outer):
                work += size
                if work > cap:
                    # The current group crosses the cap. No partial body or
                    # completed-work claim escapes the comparator.
                    return Projection("UNKNOWN")
                # Frozen for this one outer pair, even though earlier groups
                # could already grow the relation.
                births = masks[y] & (FULL_ROW ^ masks[x])
                for z in _indices(births):
                    support[x, z] = support[x, y] | support[y, z]
                masks[x] |= births
                size += births.bit_count()
        if tuple(masks) == frozen:
            break
    facts = [
        [["ancestor", ALPHABET[x], ALPHABET[y]], [i + 1 for i in _indices(support[x, y])]]
        for x in range(8) for y in _indices(masks[x])
    ]
    body = json.dumps({"facts": facts, "operator": OPERATOR},
                      sort_keys=True, separators=(",", ":")).encode("ascii")
    return Projection("BODY", body, work)


@dataclass(frozen=True)
class Pin:
    tip: str
    watermark: int
    prefix: str


def compare(store, pin, candidate, cap):
    """Optional diagnostic: call on a caller-owned stable disposable Ledger.

    Current trusted full tip and exact historical watermark+prefix are supplied
    separately from the candidate. This does not replace stage, publish or
    answer and is not an atomic receipt, authenticity or authorization.
    """
    if (type(pin) is not Pin or type(pin.tip) is not str or type(pin.prefix) is not str
            or re.fullmatch("[0-9a-f]{64}", pin.tip) is None
            or re.fullmatch("[0-9a-f]{64}", pin.prefix) is None
            or type(pin.watermark) is not int or not 0 <= pin.watermark <= 128):
        return "UNBOUND"
    try:
        _, active, prefix = store.ledger._load(pin.tip, pin.watermark)
    except (ValueError, TypeError, RecursionError):
        return "UNBOUND"
    if prefix != pin.prefix:
        return "UNBOUND"
    if any(type(v) is not tuple or len(v) != 3 or v[0] != "parent" for v in active.values()):
        return "OUT_OF_PROFILE"
    rows = tuple((i, x, y) for i, (_, x, y) in sorted(active.items()))
    result = expected(rows, cap)
    if result.status != "BODY":
        return result.status
    if type(candidate) is not bytes or len(candidate) > 28000 or candidate != result.body:
        return "MISMATCH"
    return "MATCH"
