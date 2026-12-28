"""Compare ordinary writes, immediate restoration, and funded restoration."""
from collections import defaultdict
import json
import sys
from random import Random

from reproduction.receipt_budget_dev import CAP, ROOT, SCOPE, cases, fresh, history, pool, run
from reproduction.receipt_reserve import ReserveTier

BUDGETS = (16, 24)
ARMS = ("guard", "restore", "reserve", "qualified")


def measure(seq, mode, budget, arm):
    if arm == "guard":
        hits, writes, ticks = run(seq, mode, arm, budget)
        return dict(hits=hits, writes=writes, ticks=ticks)
    t = ReserveTier(**SCOPE, mode=mode, budget=budget, reserve=arm != "restore",
                    qualify=arm == "qualified")
    try:
        ticks = 0
        for c in seq:
            r = t.step(c, CAP, **SCOPE)
            a, b = r.decision, fresh(c, mode)
            history.require(r.route in ("INITIAL", "RECHECKED") and 0 <= r.used <= CAP
                            and b.status != "UNKNOWN"
                            and (a.status, a.reason, a.binding, a.allow, a.deny) ==
                            (b.status, b.reason, b.binding, b.allow, b.deny), "quality")
            ticks += r.used
            history.require(t.attempts == t._shelf.writes <= budget and not t._shelf.errors
                            and t._shelf.reads == t.promotions, "storage")
            history.require(not t.reserve or t.attempts + t.debt <= budget, "reserve")
        return dict(hits=t.promotions, writes=t.attempts, ticks=ticks,
                    active=bool(t.home), missing=t.debt, restored=t.restored, blocked=t.blocked)
    finally:
        t.clear()


def samples():
    yield from cases()
    # New stress test: force a confirmed start and vary later locality.
    rng = Random(555)
    p = pool()
    for i in range(96):
        a = rng.sample(p, 8)
        b = rng.sample(p, rng.randint(7, 12))
        seq = a*2
        for j in range(rng.randint(12, 48)):
            seq.append(rng.choice(p) if rng.randrange(10) == 0 else b[j % len(b)])
        if i % 2:
            seq.extend(a*3)
        yield ("back" if i % 2 else "away"), str(i), "whole", seq


def rows():
    for group, name, mode, seq in samples():
        for budget in BUDGETS:
            stats = {a: measure(seq, mode, budget, a) for a in ARMS}
            yield dict(group=group, name=name, mode=mode, budget=budget, stats=stats)


def summary(records):
    groups = defaultdict(list)
    for r in records:
        if r["mode"] == "whole":
            group = r["group"] + (r["name"] if r["group"] == "fork" else "")
            groups[group, r["budget"]].append(r["stats"])
    for key, data in groups.items():
        for arm in ARMS:
            totals = [sum(s[arm].get(k, 0) for s in data)
                      for k in ("hits", "writes", "ticks", "missing")]
            diff = [s[arm]["hits"] - s["guard"]["hits"] for s in data]
            print(*key, arm, *totals, sum(d > 0 for d in diff), sum(d < 0 for d in diff),
                  min(diff), max(diff), sum(s[arm].get("active", False) for s in data))


if __name__ == "__main__":
    if sys.argv[1:] == ["--summary"]:
        path = ROOT / "results" / "receipt-reserve.jsonl"
        summary(map(json.loads, path.read_text().splitlines()))
    else:
        for row in rows():
            print(json.dumps(row), flush=True)
