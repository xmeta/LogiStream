"""Fixed-score dev bridge, never a model, timed run, or default route.

The input is a validated original symbolic Snapshot. This profile excludes
input construction and fixed-score preparation; its ticks cover logical
events, not Python comparisons, bytes, scheduler behavior, time, or RSS.
"""
from dataclasses import dataclass
from types import SimpleNamespace

from logistream.core.guided_search import _search
from logistream.core.semantic_core import Snapshot, valid
from reproduction.horn_budget_solver import Meter, Stop
from reproduction.horn_original_check import check_original


@dataclass(frozen=True)
class GuidedOriginalResult:
    status: str
    stop: str
    index: int
    search: int
    score: int
    materialize: int
    check: int
    certificate: tuple[int, ...] | None

    @property
    def used(self):
        return self.index + self.search + self.score + self.materialize + self.check


def run_fixed_guidance_original(snapshot, goal, cap, *, fixed_scores):
    """Check a real guided proof by original rule IDs under the remaining cap.

    Use only a trusted public fixed table (not a caller-provided callback).
    Quiescence exposes no cut; it must abstain even when truth is known.
    No symbolic fallback is executed.
    """
    if type(cap) is not int or cap < 0:
        raise ValueError("nonnegative integer work budget required")
    if type(snapshot) is not Snapshot or not valid(goal):
        raise ValueError("validated snapshot and goal required")
    if type(fixed_scores) is not tuple or len(fixed_scores) != len(snapshot.rules):
        raise ValueError("one fixed score per original rule required")
    m = Meter(cap)
    del m.costs["slice"]
    m.costs.update(score=0, materialize=0)

    def charge(phase, n):
        m.phase = phase
        for _ in range(n):
            m.tick()

    def result(status, stop="", certificate=None):
        return GuidedOriginalResult(status, stop, certificate=certificate, **m.costs)

    def score(_, ids):
        return [fixed_scores[i] for i in ids]

    def rule_ids(nodes):
        for _, rid, _ in nodes:
            charge("materialize", 1)
            if rid != -1:
                charge("materialize", 1)
                yield rid

    try:
        # Validate the type of every fixed score under the cap before invoking
        # the trusted built-in table lookup. No custom numeric conversion code.
        for value in fixed_scores:
            charge("score", 1)
            if type(value) not in (int, float):
                return result("UNKNOWN", "malformed fixed score")
        found = _search(snapshot, goal, score, budget=cap, fair_every=0, charge=charge)
        if found.status == "NONDERIVED":
            return result("UNKNOWN", "missing negative evidence")
        if found.status != "CANDIDATE":
            return result("UNKNOWN", found.reason)
        cert = tuple(rule_ids(found.proof))
    except Stop:
        return result("UNKNOWN", m.phase)

    # In the positive branch the full-original checker only uses
    # atom equality and membership. Keep the exact original symbolic atoms
    # and rule occurrences, with no integer renaming or index reconstruction.
    original = SimpleNamespace(facts=snapshot.facts, rules=snapshot.rules, goal=goal)
    status, consumed = check_original(original, True, cert, cap - m.used)
    m.costs["check"] = consumed
    return result(status, "" if status == "VERIFIED" else "check",
                  cert if status == "VERIFIED" else None)
