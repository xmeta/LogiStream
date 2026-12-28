"""Recover every prefix write cap from one clean replay per policy."""
from collections import Counter, defaultdict
from functools import lru_cache
import json
import sys
from random import Random

from reproduction.evidence_spill import SLOTS
from reproduction.receipt_budget import BudgetTier
from reproduction.transfer_cost_dev import CAP, ROOT, SCOPE, grid, history, pool, streams
from reproduction.transfer_oracle import profile

POLICIES = ("warm", "local", "ninth", "guard")
CAPS = (8, 12, 16, 20, 24, 32, 40)


class Recorder(BudgetTier):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.log = []

    def _apply(self, code, outcomes, decision, actual):
        self.log.append((code, []))
        super()._apply(code, outcomes, decision, actual)

    def _place(self, code, receipt, target):
        shelf = self._shelf
        before, writes = bytes(shelf.directory), shelf.writes
        super()._place(code, receipt, target)
        if shelf.writes != writes:
            slot = (shelf.cursor - 1) % SLOTS
            self.log[-1][1].append((before[slot], code))


def curve(log):
    """Entry k gives physical hits if writes stop after the kth write."""
    future = Counter()
    reverse = []
    for code, changes in reversed(log):
        for old, new in reversed(changes):
            reverse.append(future[new] - future[old])
        future[code] += 1
    hits = [0]
    for delta in reversed(reverse):
        hits.append(hits[-1] + delta)
    return hits


@lru_cache(maxsize=128)
def fresh(case, mode):
    return profile.evaluate(case, CAP, mode=mode)


def run(seq, mode, policy, budget=None):
    # At most one current answer plus four RAM transfers per request.
    cls = Recorder if budget is None else BudgetTier
    limit = 5*len(seq) if budget is None else budget
    t = cls(**SCOPE, mode=mode, policy=policy, budget=limit)
    try:
        ticks = 0
        for case in seq:
            r = t.step(case, CAP, **SCOPE)
            ticks += r.used
            a, b = r.decision, fresh(case, mode)
            history.require(r.route in ("INITIAL", "RECHECKED") and 0 <= r.used <= CAP
                            and b.status != "UNKNOWN"
                            and (a.status, a.reason, a.binding, a.allow, a.deny) ==
                            (b.status, b.reason, b.binding, b.allow, b.deny), "quality")
        history.require(t._shelf.errors == 0 and t._shelf.reads == t.promotions
                        and t.attempts == t._shelf.writes <= limit, "file")
        if budget is not None:
            return t.promotions, t.attempts, ticks
        hits = curve(t.log)
        history.require(len(hits) == t.attempts + 1 and hits[-1] == t.promotions, "curve")
        return dict(hits=hits, ticks=ticks, switches=t.switches, early=t.early, behind=t.behind)
    finally:
        t.clear()


def cases():
    for overlap, duration, back, seq in grid():
        yield ("return" if back else "stop"), f"{overlap}-{duration}", "whole", seq
    p = pool()
    a, b = p[:8], p[9:18]
    for name, tail in (("B", (b*5)[20:44]), ("A", a*3)):
        yield "fork", name, "whole", a*2 + (b*3)[:20] + tail
    # Stress generalization beyond the two fixed cycles. Keep the same
    # policies and caps across noisy phase changes and returns.
    rng = Random(552)
    for i in range(128):
        seq = []
        for _ in range(4):
            cycle = rng.sample(p, rng.randint(5, 14))
            for j in range(rng.randint(12, 44)):
                seq.append(rng.choice(p) if rng.randrange(10) == 0 else cycle[j % len(cycle)])
        yield "noise", str(i), "whole", seq
    for name, mode, seq in streams():
        yield "legacy", name, mode, seq


def rows():
    for group, name, mode, seq in cases():
        stats = {p: run(seq, mode, p) for p in POLICIES}
        for p in POLICIES:
            hits = stats[p]["hits"]
            actual, writes, ticks = run(seq, mode, p, 24)
            history.require(writes == min(24, len(hits)-1) and hits[writes] == actual, "cap")
            stats[p]["ticks24"] = ticks
        yield dict(group=group, name=name, mode=mode, stats=stats)


def summary(records):
    groups = defaultdict(list)
    for r in records:
        if r["mode"] == "whole":
            groups[r["group"]].append(r["stats"])
    for name, data in groups.items():
        for k in (16, 24):
            diff = [s["guard"]["hits"][:k+1][-1] - s["warm"]["hits"][:k+1][-1] for s in data]
            print(name, k, "wins/losses/range", sum(d > 0 for d in diff),
                  sum(d < 0 for d in diff), min(diff), max(diff))
        for p in POLICIES:
            curves = [s[p]["hits"] for s in data]
            totals = [sum(c[min(k, len(c)-1)] for c in curves) for k in CAPS]
            print(name, p, *totals, sum(c[-1] for c in curves), sum(len(c)-1 for c in curves),
                  sum(min(len(c)-1, 24) for c in curves), sum(s[p]["ticks24"] for s in data),
                  sum(any(x > y for x, y in zip(c, c[1:])) for c in curves))


if __name__ == "__main__":
    if sys.argv[1:] == ["--summary"]:
        path = ROOT / "results" / "receipt-budget.jsonl"
        summary(map(json.loads, path.read_text().splitlines()))
    else:
        for row in rows():
            print(json.dumps(row), flush=True)
