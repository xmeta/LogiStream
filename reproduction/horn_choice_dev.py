"""Paired counterfactual measurement. Only the selected time feeds each policy."""
import gc
import json
from math import ceil
import platform
from random import Random
from statistics import median
import sys
from time import perf_counter_ns

from reproduction.horn_cdph_dev import ROOT, NAMES, execute, fingerprint, fixture
from reproduction.horn_choice import ARMS, Choice

POLICIES = ("all", "pair", "density")
RESULT = ROOT / "results/horn-choice-dev.jsonl"
REPEATS = 3


def cases():
    for name in NAMES:
        yield name, fixture(name)
    # Same goal, rules and input vocabulary. Different patterns of seed withdrawal.
    for n in (24, 48, 72):
        rules = tuple((i, ((i-1) % n,)) for i in range(n))
        for pattern, changes in (("stable", ((0,),) + ((),)*95),
                                 ("toggle", ((0,),)*96)):
            yield f"{pattern}{n}", (rules, n-1, (0,), changes)


def schedules():
    rng = Random(567)
    old = list(NAMES)
    new = [n for n, _ in cases() if n not in NAMES]
    for label, names in (("legacy", old), ("alternate", new)):
        order = []
        for _ in range(24):
            if label == "legacy":
                rng.shuffle(names)
            order.extend(names)
        yield label, order
    yield "shift", [n for n in new for _ in range(24)]


def trial(data, refs, order, seed):
    rng = Random(seed)
    policies = {p: Choice(p) for p in POLICIES}
    for name in order:
        case = data[name]
        decisions, cost = {}, {}
        for p, model in policies.items():
            start = perf_counter_ns()
            decisions[p] = model.select(case)
            cost[p] = perf_counter_ns() - start
        arms = list(ARMS)
        rng.shuffle(arms)
        times = {}
        for a in arms:
            start = perf_counter_ns()
            value = execute(case, a)
            times[a] = perf_counter_ns() - start
            if value != refs[name, a]:
                raise ValueError("unstable checked execution")
        feedback = {}
        for p, model in policies.items():
            arm = decisions[p][1]
            start = perf_counter_ns()
            model.observe(decisions[p], times[arm])
            feedback[p] = [arm, cost[p] + (perf_counter_ns() - start)]
        yield [name, times, feedback]


def generate():
    data = dict(cases())
    refs = {}
    for name, case in data.items():
        for arm in ARMS:
            execute(case, arm, audit=True)
            refs[name, arm] = execute(case, arm)
    yield dict(base="ef877ed1f61348631090eb62ed6bf75a1c0c7af3",
               python=platform.python_version(), machine=platform.machine(),
               cases={n: fingerprint(c) for n, c in data.items()})
    for label, order in schedules():
        for seed in range(REPEATS):
            gc.collect()
            yield dict(series=label, seed=seed, steps=list(trial(data, refs, order, seed)))


def stats(data, order, row):
    policies = {p: Choice(p) for p in POLICIES}
    costs = {a: [] for a in ARMS + POLICIES}
    for expected, (name, times, feedback) in zip(order, row["steps"], strict=True):
        if name != expected or set(times) != set(ARMS) or set(feedback) != set(POLICIES):
            raise ValueError("step")
        for a, ns in times.items():
            if type(ns) is not int or ns <= 0:
                raise ValueError("time")
            costs[a].append(ns)
        for p, model in policies.items():
            decision = model.select(data[name])
            a, extra = feedback[p]
            if decision[1] != a or type(extra) is not int or extra <= 0:
                raise ValueError("decision or overhead")
            model.observe(decision, times[a])
            costs[p].append(times[a] + extra)
    oracle = list(map(min, zip(*(costs[a] for a in ARMS))))
    best = min(sum(costs[a]) for a in ARMS)
    gap = best - sum(oracle)
    for a, values in costs.items():
        slow = sum(5*x >= 6*y for x, y in zip(values, costs["rebuild"]))
        regret = sorted(x/y - 1 for x, y in zip(values, oracle))
        yield a, (sum(values)/1e6, sum(values)/best,
                  (best - sum(values))/gap if gap else 0,
                  regret[ceil(.95*len(values))-1], slow)


def report(records):
    data = dict(cases())
    if records[0]["cases"] != {n: fingerprint(c) for n, c in data.items()}:
        raise ValueError("input")
    expected = [(label, order, seed) for label, order in schedules() for seed in range(REPEATS)]
    groups = {}
    for (label, order, seed), row in zip(expected, records[1:], strict=True):
        if (row["series"], row["seed"]) != (label, seed):
            raise ValueError("trial")
        for a, values in stats(data, order, row):
            groups.setdefault((label, a), []).append(values)
    for (label, a), values in groups.items():
        ms, ratio, saved, p95, slow = map(median, zip(*values))
        yield f"|{label}|{a}|{ms:.2f}|{ratio:.3f}|{saved:.1%}|{p95:.1%}|{slow}|"


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(*report(list(map(json.loads, RESULT.read_text().splitlines()))), sep="\n")
    elif not sys.argv[1:]:
        for row in generate():
            print(json.dumps(row), flush=True)
    else:
        raise SystemExit("use --check or no arguments")
