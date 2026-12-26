"""Verify alternatives after withdrawals and compare binary-fork policies."""
import json
import sys
from statistics import median
from time import perf_counter_ns

from logistream.experiments.branch_suffix import BranchAudit, RepeatedForkAudit
from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.shared_suffix import SuffixAudit
from reproduction.retention_control import load, pato, stage_inputs

MODES = ("single", "direct", "split")


def forks(case):
    m = RowFirst()
    for x in range(32):
        m.update(2*x, (False, x, 100))
        m.update(2*x+1, (False, x, 200))
    for start, length in [(100, 24), (200, 32)]:
        for i in range(length):
            m.update(start+i, (False, start+i, start+i+1))
    stages = []
    lo = 0
    for i in range(48):
        left = case == "stable" or i % 4 in (0, 3)
        right = case != "both" or i % 4 != 2
        m.update(124, (False, 124, 999) if left else None)
        m.update(232, (False, 232, 999) if right else None)
        claims = []
        for x in range(32):
            q = x, 999
            a = m.ask(*q)
            expected = ()
            if left:
                expected = (2*x+1, *range(65, 89), len(m.history)-1)
            elif right:
                expected = (2*x+2, *range(89, 121), len(m.history))
            if a.path != expected:
                raise ValueError("unexpected fallback")
            claims.append((q, a))
        stages.append((lo, len(m.history), m.tip, claims))
        lo = len(m.history)
    return m.history, stages


def run(history, stages, budget, mode):
    if mode == "repeat":
        audit = RepeatedForkAudit(budget)
    elif mode == "single":
        audit = SuffixAudit(budget)
    else:
        audit = BranchAudit(budget, split=mode == "split")
    _, end, base, first = stages[0]
    if not audit.advance(bytes(32), history[:end], base):
        raise ValueError("replay")
    start = perf_counter_ns()
    if not audit.verify(base, first):
        raise ValueError("initial mismatch")
    for lo, hi, tip, claims in stages[1:]:
        if not audit.advance(base, history[lo:hi], tip) or not audit.verify(tip, claims):
            raise ValueError("verification mismatch")
        base = tip
    elapsed = perf_counter_ns()-start
    m = audit._reference
    if m.peak > budget:
        raise ValueError("budget")
    return elapsed, [m.builds, m.peak, getattr(m, "forks", 0), getattr(m, "tails", 0)]


def compare(history, stages, graph, kind, seed, budget, modes=MODES):
    times = {k: [] for k in modes}
    counts = {}
    for i in range(6):
        j = (seed+i) % 3
        for mode in modes[j:]+modes[:j]:
            elapsed, c = run(history, stages, budget, mode)
            if counts.setdefault(mode, c) != c:
                raise ValueError("unstable counts")
            times[mode].append(elapsed)
    print(json.dumps(dict(graph=graph, kind=kind, seed=seed, budget=budget,
                          counts=counts, times_ns=times,
                          ratios={k: median(times[modes[-1]])/median(times[k]) for k in modes[:2]})),
          flush=True)


if __name__ == "__main__":
    modes = ("single", "split", "repeat") if "--repeat" in sys.argv else MODES
    for kind in ("stable", "fallback", "both"):
        history, stages = forks(kind)
        for budget in (1024, 8192):
            compare(history, stages, "fork", kind, 901, budget, modes)
    for name, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for seed in range(901, 905):
            for kind in ("fixed", "mixed"):
                history, stages = stage_inputs(before, after, seed, kind)
                for budget in (8192, 32768):
                    compare(history, stages, name, kind, seed, budget, modes)
