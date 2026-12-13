"""Experimental negative certificate verifier for finite positive ground Horn.

A checked blocker is not explicit negation or the existing Rust proof format.
No dispatch or default changes. Snapshot is the caller-admitted trusted input;
a proposer and its indexes are not trusted. Work is a logical counter only.
"""
from dataclasses import dataclass

from logistream.core.semantic_core import Snapshot, valid


@dataclass(frozen=True)
class NegativeCheck:
    status: str  # ACCEPTED, REJECTED, UNKNOWN
    work: int
    reason: str = ""


def verify_blocker(snap, identity, query, blocked, *, budget, max_atoms=10000):
    """Check the entire original rule tuple, never a proposer-selected subset.

    ACCEPTED proves query absent from the least model of this snapshot.
    Each metadata check, certificate atom, rule header, and examined premise
    costs one tick. Snapshot admission/identity computation and Python
    operation internals are not bounded by this counter. The visible set
    cardinality cap is not a process-memory limit.
    """
    if (type(snap) is not Snapshot or type(identity) is not str
            or not valid(query) or type(blocked) is not frozenset
            or type(budget) is not int or budget < 0
            or type(max_atoms) is not int or max_atoms <= 0):
        return NegativeCheck("REJECTED", 0, "input")
    if len(blocked) > max_atoms:
        return NegativeCheck("UNKNOWN", 0, "atom limit")
    used = 0

    class Exhausted(Exception):
        pass

    def tick():
        nonlocal used
        if used == budget:
            raise Exhausted
        used += 1

    try:
        tick()
        if identity != snap.identity:
            return NegativeCheck("REJECTED", used, "snapshot")
        # Validate members before relying on set membership or equality.
        for atom in blocked:
            tick()
            if not valid(atom) or atom in snap.facts:
                return NegativeCheck("REJECTED", used, "invalid or factual atom")
        if query not in blocked:
            return NegativeCheck("REJECTED", used, "query")
        for head, body in snap.rules:
            tick()
            if head not in blocked:
                continue
            for atom in body:
                tick()
                if atom in blocked:
                    break
            else:
                return NegativeCheck("REJECTED", used, "unblocked producer")
        return NegativeCheck("ACCEPTED", used)
    except Exhausted:
        return NegativeCheck("UNKNOWN", used, "budget")
