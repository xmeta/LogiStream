"""Fixed synthetic backlink check, not a summary verifier."""
from dataclasses import dataclass
from hashlib import sha256
from json import loads

from reproduction.raw_record_dev import CODECS, LIMIT, restore


@dataclass(frozen=True)
class Backlink:
    rid: int
    tip: str
    begin: int
    end: int
    digest: str


def trace(block, original, backlink):
    """The original is independently selected by the trusted fixture."""
    if type(backlink) is not Backlink or original is None:
        return "UNKNOWN"
    if (any(type(v) is not int for v in (backlink.rid, backlink.begin, backlink.end))
            or type(backlink.tip) is not str or type(backlink.digest) is not str):
        return "UNKNOWN"
    binding, raw = original
    if (loads(binding)["id"] != [backlink.rid, backlink.tip]
            or not 0 <= backlink.begin < backlink.end <= len(raw)):
        return "UNKNOWN"
    try:
        _, restored = restore(block, original, CODECS[1], LIMIT)
    except ValueError:
        return "UNKNOWN"
    actual = sha256(restored[backlink.begin:backlink.end]).hexdigest()
    return "TRACEABLE" if actual == backlink.digest else "UNKNOWN"
