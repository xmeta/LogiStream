"""Measure proof representation and admission under equal payload byte caps."""
import json
import sys
import tracemalloc
from statistics import median
from time import perf_counter_ns as clock

from logistream.experiments.proof_budget import BudgetAudit, PrefixAudit
from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.retention_control import load, pato, stage_inputs

MODES = ("flat", "compact", "repeat", "gds")
BUDGETS = (8192, 32768)
KINDS = ("moving", "fixed", "mixed")
SEEDS = range(861, 865)


def run(history, stages, budget, mode, trace=False):
    policy = mode if mode in ("repeat", "gds") else "lru"
    if mode == "prefix":
        audit = PrefixAudit(budget)
    else:
        audit = BudgetAudit(budget, compact=mode != "flat", policy=policy)
    _, end, base, first = stages[0]
    if not audit.advance(bytes(32), history[:end], base):
        raise ValueError("initial replay failed")
    if trace:
        tracemalloc.start()
    try:
        start = clock()
        if not audit.verify(base, first):
            raise ValueError("initial verification failed")
        for lo, hi, tip, claims in stages[1:]:
            if not audit.advance(base, history[lo:hi], tip) or not audit.verify(tip, claims):
                raise ValueError("verification failed")
            base = tip
        elapsed = clock() - start
        if trace:
            return tracemalloc.get_traced_memory()
    finally:
        if trace:
            tracemalloc.stop()
    ref = audit._reference
    if ref.peak > budget:
        raise ValueError("proof budget exceeded")
    return [elapsed, ref.builds, ref.reused, ref.evictions, ref.oversize, ref.peak]


def compare(history, stages, budget, seed):
    runs = {k: [] for k in MODES}
    for i in range(len(MODES)):
        shift = (seed+i) % len(MODES)
        for mode in MODES[shift:] + MODES[:shift]:
            runs[mode].append(run(history, stages, budget, mode))
    traced = {}
    if seed == SEEDS.start:
        traced = {k: run(history, stages, budget, k, trace=True) for k in MODES}
    return dict(seed=seed, budget=budget, runs=runs, traced=traced)


def chain(churn):
    producer = RowFirst()
    for i in range(128):
        producer.update(i, (False, i, i+1))
    stages = []
    start = 0
    for i in range(48):
        if churn:
            producer.update(127, (False, 127, 128))
        else:
            producer.update(128, (False, 201, 202))
        last = len(producer.history) if churn else 128
        claims = []
        for target in range(97, 129):
            a = producer.ask(0, target)
            expected = tuple(range(1, target)) + (last if target == 128 else target,)
            if a.path != expected:
                raise ValueError("chain witness mismatch")
            claims.append((a.query, a))
        stages.append((start, len(producer.history), producer.tip, claims))
        start = len(producer.history)
    return producer.history, stages


def main():
    for name, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for seed in SEEDS:
            for kind in KINDS:
                history, stages = stage_inputs(before, after, seed, kind)
                for budget in BUDGETS:
                    print(json.dumps(dict(graph=name, kind=kind,
                                          **compare(history, stages, budget, seed))), flush=True)
    for churn in (False, True):
        history, stages = chain(churn)
        for budget in (8192, 131072):
            print(json.dumps(dict(graph="chain", kind="replace" if churn else "stable",
                                  **compare(history, stages, budget, SEEDS.start))), flush=True)


def summarize(rows):
    for graph in ("envo", "pato", "chain"):
        kinds = ("stable", "replace") if graph == "chain" else KINDS
        for kind in kinds:
            for budget in ((8192, 131072) if graph == "chain" else BUDGETS):
                group = [r for r in rows if (r["graph"], r["kind"], r["budget"])
                         == (graph, kind, budget)]
                if sorted(r["seed"] for r in group) != list(SEEDS[:1] if graph == "chain" else SEEDS):
                    raise ValueError("inconsistent seeds")
                times = [{k: median(x[0] for x in r["runs"][k]) for k in MODES} for r in group]
                ratios = {k: round(median(t[k]/t["compact"] for t in times), 3) for k in MODES}
                yield graph, kind, budget, ratios, round(median(t["compact"]/t["flat"] for t in times), 3)


if __name__ == "__main__":
    if sys.argv[1:] == ["--summary"]:
        for row in summarize([json.loads(line) for line in sys.stdin]):
            print(json.dumps(row))
    else:
        main()
