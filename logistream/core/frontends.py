"""Four explicit surface forms of a positive ground prami atom.

The caller supplies the trusted person vocabulary and any admission decision.
These functions never mutate a snapshot or infer which language was intended.
"""
import json
import re

from logistream.core.semantic_core import LOJBAN, TOKEN

_DATALOG = re.compile(r"prami\(([a-z]+),([a-z]+)\)\.")
_ACTIVE = re.compile(r"([A-Z][a-z]*) loves ([A-Z][a-z]*)\.")
_PASSIVE = re.compile(r"([A-Z][a-z]*) is loved by ([A-Z][a-z]*)\.")


def _json_object(pairs):
    if len(pairs) != 1 or pairs[0][0] != "prami":
        raise ValueError("expected a single prami member")
    return dict(pairs)


def _arguments(language, text):
    if language == "lojban":
        match = LOJBAN.fullmatch(text)
        if match:
            x, exchange, y = match.groups()
            return (y, x) if exchange else (x, y)
    elif language == "english":
        match = _ACTIVE.fullmatch(text)
        if match:
            return match[1].lower(), match[2].lower()
        match = _PASSIVE.fullmatch(text)
        if match:
            return match[2].lower(), match[1].lower()
    elif language == "datalog":
        match = _DATALOG.fullmatch(text)
        if match:
            return match.groups()
    elif language == "json":
        obj = json.loads(text, object_pairs_hook=_json_object)
        if type(obj) is dict and type(obj["prami"]) is list and len(obj["prami"]) == 2:
            return obj["prami"]
    raise ValueError("unsupported form")


def propose(language: str, raw: bytes, persons: frozenset[str]) -> tuple[str, str, str]:
    """Compile a bounded complete frame or raise ValueError for abstention."""
    if type(raw) is not bytes or len(raw) > 256 or type(language) is not str:
        raise ValueError("invalid frame")
    args = _arguments(language, raw.decode("utf-8"))
    if any(type(x) is not str or not TOKEN.fullmatch(x) or x not in persons for x in args):
        raise ValueError("unknown person")
    return ("prami", *args)
