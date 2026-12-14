"""Budgeted forward proof search with an untrusted candidate order (issue #55).

A candidate is a legal rule application: a rule whose body atoms are all
derived and whose head is not. Its stable legal ID is the rule index. An
optional ``order`` callable returns a list or tuple with one real score per
current candidate; scores only choose
which candidate fires next. Every legal candidate stays in the agenda, so with
enough budget the search saturates. ``fair_every=k`` makes every k-th firing
take the candidate that has waited longest, independent of the scores.

Outcomes keep the existing semantics. VERIFIED requires the extracted proof to
pass ``semantic_core.verify`` for this snapshot and query. NONDERIVED is
reported only after complete saturation. Budget exhaustion, nonfinite or
malformed scores, an exception from ``order``, and a failed check give
UNKNOWN. Scores never accept. Threat model: the score values are untrusted;
the ``order`` code itself is trusted not to use introspection (frames,
object.__setattr__) to reach the search's internals, which no in-process
Python API can prevent.
"""
from collections import defaultdict
from dataclasses import dataclass
import math
import numbers

from logistream.core.semantic_core import Snapshot, valid, verify


@dataclass(frozen=True)
class Result:
    status: str
    proof: tuple
    firings: int   # rule applications (the rule-visit budget unit)
    scored: int    # candidate scores requested from ``order``
    checks: int
    reason: str = ''


class State:
    """View handed to ``order``. ``derived`` is a fresh frozenset copy, so an
    untrusted order cannot change the search's own derived set."""
    __slots__ = ('snapshot', 'query', 'derived', 'step')

    def __init__(self, snapshot, query, derived):
        self.snapshot, self.query, self.derived, self.step = snapshot, query, derived, 0


def search(snap, query, order=None, *, budget, fair_every=0):
    return _search(snap, query, order, budget=budget, fair_every=fair_every)


def _search(snap, query, order, *, budget, fair_every, charge=None, on_quiescence=None):
    # The trusted dev-only charge hook enables raw positive candidates, never
    # VERIFIED; public search retains its own verifier and return contract.
    if on_quiescence is not None and charge is None:
        raise ValueError("a development quiescence hook requires a work meter")
    if type(snap) is not Snapshot or not valid(query):
        raise ValueError('snapshot or query')
    if type(budget) is not int or budget < 0 or type(fair_every) is not int or fair_every < 0:
        raise ValueError('budget or fair_every')
    if charge is not None:
        charge("index", 2 * len(snap.facts))
    derived = set(snap.facts)
    state = State(snap, query, frozenset(derived))
    support = {}                      # derived atom -> rule id (facts: -1)
    waiting = defaultdict(list)       # atom -> rules whose body needs it
    missing = {}
    agenda = {}                       # rule id -> arrival tick
    tick = 0
    for i, (head, body) in enumerate(snap.rules):
        if charge is not None:
            charge("index", 1 + len(body))
        need = {a for a in body if a not in derived}
        if charge is not None:
            charge("index", len(need))
        missing[i] = len(need)
        for a in need:
            waiting[a].append(i)
        if not need and head not in derived:
            agenda[i] = tick
    firings = scored = 0

    def done(status, proof=(), checks=0, reason=''):
        return Result(status, proof, firings, scored, checks, reason)

    def finish():
        proof = _proof(snap, support, query, charge=charge)
        if charge is not None:
            return done("CANDIDATE", proof)
        if verify(snap, snap.identity, query, proof, max(1, len(proof))):
            return done('VERIFIED', proof, 1)
        return done('UNKNOWN', (), 1, 'check failed')

    if query in derived:
        return finish()
    while True:
        if charge is not None:
            charge("search", 1 + len(agenda))
        for i in [i for i in agenda if snap.rules[i][0] in derived]:
            del agenda[i]             # head already derived by another rule
        if not agenda:
            if on_quiescence is not None:
                return on_quiescence(snap, query, derived)
            return done('NONDERIVED')
        if firings >= budget:
            return done('UNKNOWN', reason='budget')
        if charge is not None:
            charge("search", len(agenda))
        ids = tuple(sorted(agenda))
        if order is None or (fair_every and (firings + 1) % fair_every == 0):
            if charge is not None:
                charge("search", len(ids))
            pick = min(ids, key=lambda i: (agenda[i], i))
        else:
            if charge is not None:
                # Fixed table lookup, state copy, three score-validation
                # passes and score selection proper.
                charge("score", len(derived) + 5 * len(ids))
            state.derived = frozenset(derived)
            scored += len(ids)
            try:
                raw = order(state, ids)
            except Exception:  # untrusted scorer failure abstains
                return done('UNKNOWN', reason='order failed')
            if type(raw) not in (list, tuple):  # e.g. ndarray: pass .tolist()
                return done('UNKNOWN', reason='malformed scores')
            if len(raw) != len(ids):
                return done('UNKNOWN', reason='misaligned scores')
            if not all(isinstance(x, numbers.Real) and not isinstance(x, bool) for x in raw):
                return done('UNKNOWN', reason='malformed scores')
            try:
                scores = [float(x) for x in raw]
            except Exception:  # overflow or a hostile __float__
                return done('UNKNOWN', reason='malformed scores')
            if not all(math.isfinite(x) for x in scores):
                return done('UNKNOWN', reason='nonfinite scores')
            pick = max(range(len(ids)), key=lambda k: (scores[k], -ids[k]))
            pick = ids[pick]
        if charge is not None:
            charge("search", 1)
        del agenda[pick]
        firings += 1
        state.step = firings
        head = snap.rules[pick][0]
        if head in derived:
            continue
        derived.add(head)
        support[head] = pick
        if head == query:
            return finish()
        tick += 1
        for j in waiting.pop(head, ()):
            if charge is not None:
                charge("search", 1)
            missing[j] -= 1
            if missing[j] == 0 and snap.rules[j][0] not in derived:
                agenda[j] = tick


def _proof(snap, support, query, *, charge=None):
    nodes, index = [], {}

    def visit(a):
        stack = [(a, False)]
        while stack:
            if charge is not None:
                charge("search", 1)
            atom, expanded = stack.pop()
            if atom in index:
                continue
            r = support.get(atom, -1)
            body = snap.rules[r][1] if r >= 0 else ()
            if charge is not None:
                charge("search", len(body))
            if expanded or not body:
                index[atom] = len(nodes)
                nodes.append((atom, r, tuple(index[b] for b in body)))
            else:
                stack.append((atom, True))
                stack.extend((b, False) for b in reversed(body) if b not in index)

    visit(query)
    if charge is not None:
        charge("search", len(nodes))
    return tuple(nodes)
