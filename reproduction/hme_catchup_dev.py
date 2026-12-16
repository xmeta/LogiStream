"""Fixed #109 development control; not a router, authority or production store."""
from dataclasses import dataclass
import sqlite3

from logistream.core.ledger import Ledger, Record, parse, solve, transition
from logistream.experiments.hme_gate import Address, Kind, Version, read_plan

_TARGET = "parent(a,b)"
_OTHER = "parent(g,h)"
_QUERY = "ancestor(a,b)"


def address(tip, position):
    return Address(
        Version(tip, "parents-v1", "catchup-dev", "no-model", "fixed-fixture", position),
        Kind.FACT, "ancestor", ("a", "b"), "direct",
    )


@dataclass(frozen=True)
class Reading:
    status: str
    candidate_used: bool = False
    supports: tuple[int, ...] = ()


class Catchup:
    """One cooperative owner, one append-only Ledger, in-memory derived state."""

    def __init__(self, ledger):
        if type(ledger) is not Ledger:
            raise TypeError("expected the fixture Ledger")
        self._ledger = ledger
        self._state = (0, ())

    @staticmethod
    def _supported(events):
        return all(record.raw in (_TARGET, _OTHER) for record in events)

    def deliver(self, tip, position, record):
        """Verify a canonical positional event; gaps require redelivery."""
        if (type(tip) is not str or type(position) is not int or position < 1
                or type(record) is not Record
                or any(type(field) is not str for field in (record.raw, record.source, record.status))
                or type(record.acquired) is not int or type(record.ref) is not int):
            return "rejected"
        try:
            _, history, _ = self._ledger.read(tip)
        except (ValueError, sqlite3.Error):
            return "rejected"
        if (not self._supported(history) or position > len(history)
                or history[position - 1] != record):
            return "rejected"
        record = history[position - 1]
        applied, supports = self._state
        if position <= applied:
            return "duplicate"
        if position != applied + 1:
            return "gap"

        # Apply only the direct-parent projection. _OTHER is disconnected by
        # this profile, not graded irrelevant by an untrusted sender.
        projected = set(supports)
        if record.raw == _TARGET:
            if record.status == "ADMIT":
                projected.add(record.ref)
            elif record.status in ("RETRACT", "EXPIRE"):
                if record.ref not in projected:
                    return "rejected"
                projected.remove(record.ref)
        self._state = (position, tuple(sorted(projected)))
        return "applied"

    def read(self, tip, query, *, allowed, budget):
        """Decide through the strict route; report actual candidate use separately."""
        if type(tip) is not str or allowed is not True or type(budget) is not int or budget < 1:
            return Reading("UNKNOWN")
        try:
            snapshot, history, actual_tip = self._ledger.read(tip)
            current = address(actual_tip, len(history))
            if not read_plan(query, current.version, None, allowed=True, budget=budget):
                return Reading("UNKNOWN")
            if query != current:
                return Reading("UNKNOWN")
            exact = solve(snapshot, actual_tip, _QUERY)
            if exact.status != "VERIFIED":
                return Reading(exact.status)
            if not exact.recheck(snapshot, actual_tip, _QUERY):
                return Reading("UNKNOWN")

            # The exact proof is over atoms. Recover active origin IDs from
            # the authoritative history, not from the optional projection.
            events, active = [], {}
            for record in history:
                transition(events, active, record)
            target = parse(_TARGET, "parent")
            supports = tuple(sorted(i for i, atom in active.items() if atom == target))
        except (ValueError, sqlite3.Error):
            return Reading("UNKNOWN")

        position, projected = self._state
        # Do not advance the delivery cursor for an unseen event. A whole
        # suffix of independently read disconnected changes is safe to ignore
        # for this read only; any target event still needs ordered application.
        unrelated_suffix = all(event.raw == _OTHER for event in history[position:])
        available = (current if self._supported(history) and position <= len(history)
                     and unrelated_suffix else None)
        plan = read_plan(query, current.version, available, allowed=True, budget=budget)
        if len(plan) == 2 and projected and projected == supports:
            return Reading(exact.status, True, projected)
        return Reading(exact.status, False, supports)
