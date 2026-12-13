"""Fixed synthetic #69: paired structural visits, not time."""
from collections import Counter
import json

from reproduction.horn_budget_solver import Meter, Query, cone, forward, make_index, oracle, run, verify

CAP = 65536
MODES = ("shared", "copy", "edit", "reverse")


def stream(noise, mode):
    rules = tuple((100+i, (200+i,)) for i in range(noise)) + (
        (2, (0,)), (3, (2, 1)), (4, (5,)), (5, (4,)), (4, (3,)))
    for i, (facts, goal) in enumerate((((0,), 2), ((0, 1), 4), ((0,), 3), ((0,), 5),
                                       ((1,), 2), ((0, 1), 5), ((0, 1), 3), ((0,), 4))):
        current = rules
        if mode == "copy":
            current = tuple((h, tuple(list(bs))) for h, bs in rules)
        elif i % 2 and mode == "edit":
            current = rules[:-1] + ((4, (6,)),)
        elif i % 2 and mode == "reverse":
            current = rules[::-1]
        yield Query(frozenset(facts), current, goal)


def _same(old, new, meter):
    meter.tick()
    if old is new:
        return True
    if old is None or len(old) != len(new):
        return False
    for (h, bs), (k, cs) in zip(old, new):
        meter.tick()
        if h != k or len(bs) != len(cs):
            return False
        for a, b in zip(bs, cs):
            meter.tick()
            if a != b:
                return False
    return True


def _batch(queries, reuse):
    previous = None
    for q in queries:
        m = Meter(CAP)
        m.costs.update(bind=0, output=0)
        m.phase = "bind"
        if not reuse or not _same(previous, q.rules, m):
            m.phase = "index"
            prod, cons, empty = make_index(q, m)
        previous = q.rules
        m.phase = "slice"
        allowed = cone(q, prod, m)
        m.phase = "search"
        search = forward(q, prod, cons, empty, allowed, m)
        while True:
            try:
                next(search)
            except StopIteration as done:
                yes, cert = done.value
                break
        m.phase = "check"
        if not verify(q, prod, yes, cert, m):
            raise AssertionError("invalid certificate")
        m.phase = "output"
        m.tick()
        yield yes, cert, m.costs


def _external(q, yes, cert):
    if yes:
        reached = set(q.facts)
        for i in cert:
            h, bs = q.rules[i]
            if not set(bs) <= reached:
                return False
            reached.add(h)
        return q.goal in reached
    return (q.goal in cert and not q.facts.intersection(cert)
            and all(h not in cert or cert.intersection(bs) for h, bs in q.rules))


def compare(noise, mode):
    if noise not in (0, 64) or mode not in MODES:
        raise ValueError("fixed stream only")
    queries = tuple(stream(noise, mode))
    cold, warm = Counter(), Counter()
    positive = 0
    for q, a, b in zip(queries, _batch(queries, False), _batch(queries, True), strict=True):
        yes, cert, costs = a
        baseline = run(q, "slice_resume", CAP)
        if (a[:2] != b[:2] or yes != oracle(q) or not _external(q, yes, cert)
                or baseline["status"] != ("VERIFIED" if yes else "NONDERIVED")
                or any(baseline[k] != costs[k] for k in ("index", "slice", "search", "check"))
                or any(costs[k] != b[2][k] for k in ("slice", "search", "check", "output"))):
            raise AssertionError("paired comparison mismatch")
        positive += yes
        cold.update(costs)
        warm.update(b[2])
    return dict(noise=noise, mode=mode, positives=positive, negatives=len(queries)-positive,
                rebuild=cold, reuse=warm)


if __name__ == "__main__":
    print(json.dumps([compare(n, m) for n in (0, 64) for m in MODES]))
