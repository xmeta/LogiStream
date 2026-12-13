"""Handwritten dev-only controls: a dated/tense-qualified assertion is not bare."""
from hashlib import sha256
import re

from logistream.core.faithfulness import (
    Provenance, Reading, SemanticRecord, UNIQUE, UNSUPPORTED, translate,
)
from logistream.core.semantic_core import valid


# Synthetic aliases, not a transliteration rule or a general Japanese parser.
NAMES = {"リン": "lin", "ケン": "ken"}
PEOPLE = frozenset(NAMES.values())
ACTIVE = re.compile(r"(リン|ケン)が(リン|ケン)を愛する。")
PASSIVE = re.compile(r"(リン|ケン)が(リン|ケン)に愛される。")


def frame(language, raw, query):
    """Only controlled Japanese is new; the other paths retain original provenance."""
    if type(language) is not str or language != "japanese":
        return translate(language, raw, PEOPLE, query)
    if type(raw) is not bytes or not valid(query):
        raise ValueError("expected bytes and a caller query")
    prov = Provenance(sha256(raw).hexdigest(), language, "ja-control-dev@1", "caller")
    if len(raw) <= 256:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return SemanticRecord(prov, UNSUPPORTED, ())
        for pattern, left, right in ((ACTIVE, 1, 2), (PASSIVE, 2, 1)):
            match = pattern.fullmatch(text)
            if match:
                atom = ("prami", NAMES[match[left]], NAMES[match[right]])
                return SemanticRecord(prov, UNIQUE, (Reading("r0", frozenset({atom}), query),))
    return SemanticRecord(prov, UNSUPPORTED, ())
