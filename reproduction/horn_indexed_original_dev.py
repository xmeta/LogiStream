"""Dev-only Horn controls with shared budget and original-rule evidence.

The search is the existing whole/cone-restricted indexed forward core or
FIFO suspension, not the historical timed pilot's demand_core.Index.checked.
This module does not measure time, process memory, or rank the controls.
"""
from dataclasses import dataclass
from typing import Literal

from reproduction.horn_budget_solver import Meter, Stop, cone, forward, make_index, suspended
from reproduction.horn_original_check import check_original


@dataclass(frozen=True)
class IndexedResult:
    status: str
    index: int
    slice: int
    search: int
    materialize: int
    check: int
    stop: str
    certificate: tuple[int, ...] | frozenset[int] | None

    @property
    def used(self):
        return self.index + self.slice + self.search + self.materialize + self.check


def run_indexed_original(query, cap, *, mode: Literal["whole", "cone"]):
    """Compatibility entry point for the existing two indexed arms."""
    if mode not in ("whole", "cone"):
        raise ValueError("unknown indexed mode")
    return run_horn_original_arm(query, cap, mode=mode)


def run_horn_original_arm(query, cap, *, mode: Literal["whole", "cone", "suspended"]):
    """Run one arm on the same validated complete ordered integer-atom Query.

    Input conversion is outside this kernel boundary, for every arm.
    "suspended" uses unchanged FIFO search; it applies the immutable-export
    charge that the historical raw-candidate bridge did not include.

    Only export original rule IDs or a cut after the independent checker
    accepts it. Search ticks include generating the raw evidence; copying
    that candidate to immutable output costs another tick per member.
    """
    if type(cap) is not int or cap < 0:
        raise ValueError("nonnegative integer work budget required")
    if mode not in ("whole", "cone", "suspended"):
        raise ValueError("unknown original-evidence arm")
    m = Meter(cap)
    m.costs["materialize"] = 0

    def result(status, stop="", certificate=None):
        return IndexedResult(status=status, stop=stop, certificate=certificate, **m.costs)

    try:
        producers, consumers, empty = make_index(query, m)
        allowed = None
        if mode == "cone":
            m.phase = "slice"
            allowed = cone(query, producers, m)
        m.phase = "search"
        if mode == "suspended":
            positive, raw = suspended(query, producers, m, short_first=False)
        else:
            search = forward(query, producers, consumers, empty, allowed, m)
            while True:
                try:
                    next(search)
                except StopIteration as done:
                    positive, raw = done.value
                    break
        m.phase = "materialize"

        def charge_items():
            for item in raw:
                m.tick()
                yield item

        cert = tuple(charge_items()) if positive else frozenset(charge_items())
    except Stop:
        return result("UNKNOWN", m.phase)

    status, checked = check_original(query, positive, cert, cap - m.used)
    m.costs["check"] = checked
    if status not in ("VERIFIED", "NONDERIVED"):
        return result(status, "check")
    return result(status, certificate=cert)
