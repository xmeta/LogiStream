"""Paired controls for forced-step proof sharing, including prefix churn."""
import json
import sys
from statistics import median
from time import perf_counter_ns

from logistream.experiments.proof_budget import BudgetAudit
from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.shared_suffix import SuffixAudit
from reproduction.retention_control import load, pato, stage_inputs

MODES = ("compact", "direct", "share")


def synthetic(kind):
    m = RowFirst()
    # 32 distinct roots converge on one chain, or each has its own chain.
    for x in range(32):
        pivot = 100 + (x * 100 if kind == "separate" else 0)
        m.update(x, (False, x, pivot))
        if x == 0 or kind == "separate":
            for y in range(pivot, pivot+64):
                m.update(y, (False, y, y+1))
    start, stages = 0, []
    for i in range(48):
        if kind == "prefix":
            m.update(i % 32, (False, i % 32, 100))
        elif kind == "cut":
            m.update(132, None if i % 2 == 0 else (False, 132, 133))
        else:
            m.update(5000, (False, 5000, 5001))
        claims = []
        for x in range(32):
            q = x, 164 + (x * 100 if kind == "separate" else 0)
            a = m.ask(*q)
            if bool(a.path) != (kind != "cut" or i % 2 == 1):
                raise ValueError("unexpected chain answer")
            claims.append((q, a))
        stages.append((start, len(m.history), m.tip, claims))
        start = len(m.history)
    return m.history, stages


def run(history, stages, budget, mode):
    if mode == "compact":
        audit = BudgetAudit(budget)
    else:
        audit = SuffixAudit(budget, share=mode != "direct", fused=mode == "fused")
    _, end, base, first = stages[0]
    if not audit.advance(bytes(32), history[:end], base):
        raise ValueError("initial replay failed")
    start = perf_counter_ns()
    if not audit.verify(base, first):
        raise ValueError("first batch mismatch")
    for lo, hi, tip, claims in stages[1:]:
        if not audit.advance(base, history[lo:hi], tip) or not audit.verify(tip, claims):
            raise ValueError("verification failed")
        base = tip
    elapsed = perf_counter_ns() - start
    ref = audit._reference
    if ref.peak > budget:
        raise ValueError("payload budget exceeded")
    return elapsed, dict(builds=ref.builds, peak=ref.peak, direct=getattr(ref, "direct", 0),
                         delegated=getattr(ref, "delegated", 0))


def compare(history, stages, budget, seed, modes=MODES):
    runs = {k: [] for k in modes}
    stats = {}
    for i in range(6):
        k = (i+seed) % len(modes)
        for mode in modes[k:] + modes[:k]:
            t, counts = run(history, stages, budget, mode)
            if stats.setdefault(mode, counts) != counts:
                raise ValueError("unstable counts")
            runs[mode].append(t)
    return dict(budget=budget, seed=seed, times_ns=runs, stats=stats,
                ratios={k: median(runs[modes[-1]])/median(runs[k]) for k in modes[:2]})


if __name__ == "__main__":
    modes = ("compact", "share", "fused") if "--fused" in sys.argv else MODES
    for kind in ("stable", "prefix", "cut", "separate"):
        history, stages = synthetic(kind)
        for budget in (8192, 131072):
            print(json.dumps(dict(graph="chain", kind=kind,
                                  **compare(history, stages, budget, 891, modes))), flush=True)
    for name, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for seed in range(891, 895):
            for kind in ("fixed", "moving", "mixed"):
                history, stages = stage_inputs(before, after, seed, kind)
                for budget in (8192, 32768):
                    print(json.dumps(dict(graph=name, kind=kind,
                                          **compare(history, stages, budget, seed, modes))), flush=True)
