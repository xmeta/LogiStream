"""Fixed-score dev bridge, never a model, timed run, or default route.

The input is a validated original symbolic Snapshot. This profile excludes
input construction and fixed-score preparation; its ticks cover logical
events, not Python comparisons, bytes, scheduler behavior, time, or RSS.
"""
from collections import defaultdict
from dataclasses import dataclass
from types import SimpleNamespace

from logistream.core.guided_search import _search
from logistream.core.semantic_core import Snapshot, valid
from reproduction.horn_budget_solver import Meter, Stop
from reproduction.horn_original_check import check_original, check_original_symbolic_cut


@dataclass(frozen=True)
class GuidedOriginalResult:
    status: str
    stop: str
    index: int
    search: int
    score: int  # all score ticks, including score_type_ticks
    score_type_ticks: int
    score_calls: int  # actual table callback entries; not ticks or candidate count
    cut: int
    materialize: int
    check: int
    certificate: tuple[int, ...] | frozenset[tuple[str, ...]] | None

    @property
    def used(self):
        return self.index + self.search + self.score + self.cut + self.materialize + self.check


@dataclass(frozen=True)
class _RawCut:
    atoms: set[tuple[str, ...]] | None


def _cut_at_quiescence(snapshot, goal, derived, charge):
    """Follow one missing premise per original producer; never fire rules."""
    producers = defaultdict(list)
    for head, body in snapshot.rules:
        charge("cut", 1)
        producers[head].append(body)
    cut, todo = {goal}, [goal]
    while todo:
        charge("cut", 1)
        head = todo.pop()
        for body in producers.get(head, ()):
            charge("cut", 1)
            for atom in body:
                charge("cut", 1)
                if atom not in derived:
                    if atom not in cut:
                        cut.add(atom)
                        todo.append(atom)
                    break
            else:
                # An apparently idle agenda is not enough: there is an
                # original producer that has no missing premise.
                return _RawCut(None)
    return _RawCut(cut)


def run_fixed_guidance_original(snapshot, goal, cap, *, fixed_scores, verify_negative=False):
    """Check a real guided proof by original rule IDs under the remaining cap.

    Use only a trusted public fixed table (not a caller-provided callback).
    By default quiescence abstains as before. Opt-in cut extraction is
    separately charged and does not run a second proof search.
    """
    if type(cap) is not int or cap < 0:
        raise ValueError("nonnegative integer work budget required")
    if type(verify_negative) is not bool:
        raise ValueError("boolean negative evidence option required")
    if type(snapshot) is not Snapshot or not valid(goal):
        raise ValueError("validated snapshot and goal required")
    if type(fixed_scores) is not tuple or len(fixed_scores) != len(snapshot.rules):
        raise ValueError("one fixed score per original rule required")
    m = Meter(cap)
    del m.costs["slice"]
    m.costs.update(score=0, cut=0, materialize=0)
    score_type_ticks = score_calls = 0

    def charge(phase, n):
        m.phase = phase
        for _ in range(n):
            m.tick()

    def result(status, stop="", certificate=None):
        return GuidedOriginalResult(status, stop, certificate=certificate,
                                    score_type_ticks=score_type_ticks,
                                    score_calls=score_calls, **m.costs)

    def score(_, ids):
        nonlocal score_calls
        score_calls += 1
        return [fixed_scores[i] for i in ids]

    def rule_ids(nodes):
        for _, rid, _ in nodes:
            charge("materialize", 1)
            if rid != -1:
                charge("materialize", 1)
                yield rid

    def atoms(raw):
        for atom in raw:
            charge("materialize", 1)
            yield atom

    hook = None
    if verify_negative:
        def hook(snap, query, derived):
            return _cut_at_quiescence(snap, query, derived, charge)

    try:
        # Validate the type of every fixed score under the cap before invoking
        # the trusted built-in table lookup. No custom numeric conversion code.
        for value in fixed_scores:
            charge("score", 1)
            score_type_ticks += 1
            if type(value) not in (int, float):
                return result("UNKNOWN", "malformed fixed score")
        found = _search(snapshot, goal, score, budget=cap, fair_every=0,
                        charge=charge, on_quiescence=hook)
        if isinstance(found, _RawCut):
            if found.atoms is None:
                return result("UNKNOWN", "incomplete agenda")
            positive, cert = False, frozenset(atoms(found.atoms))
        else:
            if found.status == "NONDERIVED":
                return result("UNKNOWN", "missing negative evidence")
            if found.status != "CANDIDATE":
                return result("UNKNOWN", found.reason)
            positive, cert = True, tuple(rule_ids(found.proof))
    except Stop:
        return result("UNKNOWN", m.phase)

    # In the positive branch the full-original checker only uses
    # atom equality and membership. Keep the exact original symbolic atoms
    # and rule occurrences, with no integer renaming or index reconstruction.
    original = SimpleNamespace(facts=snapshot.facts, rules=snapshot.rules, goal=goal)
    if positive:
        status, consumed = check_original(original, True, cert, cap - m.used)
    else:
        status, consumed = check_original_symbolic_cut(original, cert, cap - m.used)
    m.costs["check"] = consumed
    accepted = status in ("VERIFIED", "NONDERIVED")
    return result(status, "" if accepted else "check", cert if accepted else None)
