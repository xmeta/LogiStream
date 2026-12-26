"""Offline reference for when to accept a proposed warm transfer.

Only the simulator sees the future. The checked replay uses an ordinary
single file and the selected switch times, never virtual evidence.
"""
from dataclasses import dataclass

from reproduction.evidence_spill import tag, _exact_key, native as profile
from reproduction.transfer_cost_dev import (
    CAP, SCOPE, SLOTS, ShadowTier, grid, history, load, pool,
)


@dataclass(frozen=True)
class Event:
    position: int
    code: int
    hot: tuple
    targets: tuple
    seed: tuple
    candidate: int | None


def events(order):
    """Precompute the two action-independent FIFO traces on integer labels."""
    hot, recent = [], []
    fifo = [[], []]
    scores = [0, 0]
    remaining = 0
    for pos, x in enumerate(order):
        repeat = x in recent
        if repeat:
            recent.remove(x)
        recent = (recent + [x])[-SLOTS:]
        if x not in hot and len(hot) == 4:
            hit = [x in f for f in fifo]
            seeds = [False, False]
            for i, f in enumerate(fifo):
                if hit[i]:
                    scores[i] += 1
                    if i:
                        remaining = SLOTS
                    continue
                if i and remaining:
                    remaining -= 1
                    if not remaining:
                        f.clear()
                if not f:
                    seeds[i] = True
                    f.extend(hot)
                if len(f) < SLOTS or repeat:
                    f.append(x)
                    del f[:-SLOTS]
            candidate = None
            if hit[0] != hit[1]:
                i = int(hit[1])
                if scores[i] > scores[1-i] or (i == 0 and scores[0] == scores[1]):
                    candidate = i
            yield Event(pos, x, tuple(hot), tuple(map(frozenset, fifo)), tuple(seeds), candidate)
        if x in hot:
            hot.remove(x)
        hot = (hot + [x])[-4:]


def advance(states, stream, free=False):
    """Keep the best hit count and a witness for each ordered physical state."""
    for e in stream:
        following = {}
        for (leader, slots), (hits, path) in states.items():
            score = hits + int(e.code in slots)
            choices = [leader]
            if free or e.candidate == 1 - leader:
                choices.append(1 - leader)
            for choice in choices:
                switch = choice != leader
                target = e.targets[choice]
                physical = list(slots)
                copy = e.hot if switch or e.seed[choice] else ()
                for x in (*copy, e.code):
                    if x not in target or x in physical:
                        continue
                    if len(physical) < SLOTS:
                        physical.append(x)
                    else:
                        j = next(i for i, y in enumerate(physical) if y not in target)
                        physical[j] = x
                state = choice, tuple(physical)
                witness = path + (e.position,) if switch else path
                if state not in following or score > following[state][0]:
                    following[state] = score, witness
        states = following
    return states


def frontier(order):
    return advance({(0, ()): (0, ())}, events(order))


class Witness(ShadowTier):
    """Execute an offline schedule for verification only."""
    def __init__(self, path, free):
        self.free = free
        super().__init__(**SCOPE, mode="whole", warm=True)
        self.path = path
        self.position = 0

    def _choose(self, code, outcomes):
        if self.position not in self.path:
            return self.leader
        other = 1 - self.leader
        history.require(self.free or outcomes[other][0] and not outcomes[self.leader][0]
                        and self.models[other].hits >= self.models[self.leader].hits + other, "ineligible")
        return other


def replay(seq, expected, path, fresh, free=False):
    t = Witness(path, free)
    try:
        for i, case in enumerate(seq):
            t.position = i
            r = t.step(case, CAP, **SCOPE)
            a, b = r.decision, fresh[case]
            history.require((a.status, a.reason, a.binding, a.allow, a.deny) ==
                            (b.status, b.reason, b.binding, b.allow, b.deny)
                            and r.used <= CAP, "witness evidence")
        history.require(t.promotions == expected and t.switches == len(path)
                        and not t._shelf.errors, "witness score")
    finally:
        t.clear()


def labels(seq):
    return [tag(_exact_key(c)) for c in seq]


def evaluate():
    fresh = {c: profile.evaluate(c, CAP, mode="whole") for c in pool()}
    for row, (overlap, duration, back, seq) in zip(load("grid"), grid(), strict=True):
        history.require((overlap, duration, back) == (row["overlap"], row["duration"], row["back"]),
                        "grid order")
        states = frontier(labels(seq))
        best, path = max(states.values())
        replay(seq, best, path, fresh)
        for arm in ("warm", "wait", "gap", "span"):
            history.require(row["stats"][arm]["reads"] <= best, "oracle bound")
        yield dict(overlap=overlap, duration=duration, back=back,
                   best=best, switches=path, states=len(states))


if __name__ == "__main__":
    import json
    for row in evaluate():
        print(json.dumps(row), flush=True)
