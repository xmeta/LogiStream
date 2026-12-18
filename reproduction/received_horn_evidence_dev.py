"""Fixed synthetic evidence handoff; no communication or identity authority."""
from dataclasses import dataclass

from reproduction.horn_budget_solver import Query
from reproduction.horn_original_check import check_original

VERSION = "fixed-v1"
CLAIM = "goal 3 follows from the declared facts"
FACTS = frozenset({0})
RULES = ((2, (0,)), (3, (2,)))
# Immutable proof records in the trust-side synthetic archive.
ARCHIVE = (("target", (0, 1)), ("different-goal", (0,)))


@dataclass(frozen=True)
class Card:
    version: str
    claim: str
    evidence_ref: str | None


def receive(card):
    if (type(card) is not Card or type(card.version) is not str
            or type(card.claim) is not str
            or (card.version, card.claim) != (VERSION, CLAIM)
            or type(card.evidence_ref) is not str):
        return "UNKNOWN", 0
    for ref, proof in ARCHIVE:
        if ref == card.evidence_ref:
            return check_original(Query(FACTS, RULES, 3), True, proof, 5)
    return "UNKNOWN", 0
