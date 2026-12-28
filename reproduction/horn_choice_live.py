"""One backend per job, same rules, changing fact traffic."""
import gc
import json
from statistics import median
import sys
from time import perf_counter_ns

from reproduction.horn_cdph_dev import fixture, execute, ROOT
from reproduction.horn_choice import PAIRS, Choice, dispatch

RESULT = ROOT / "results/horn-choice-live.jsonl"
PLANS = (*PAIRS, "pair", "balanced", "density")
ORDERS = {"interleaved": (0, 1)*24, "reverse": (1, 0)*24,
          "transition": (0,)*24 + (1,)*24}


def jobs():
    rules, goal, inputs, edits = fixture("product32")
    return [(rules, goal, inputs, changes) for changes in (((),)*96, edits[:96])]


def run(data, order, plan):
    start = perf_counter_ns()
    model = None if plan in PAIRS else Choice(plan)
    trace = []
    for i in order:
        if model is None:
            arm = plan
            result = execute(data[i], arm)
        else:
            arm, result = dispatch(model, data[i], execute)
        trace.append((arm, result[0]["NONDERIVED"]))
    return perf_counter_ns() - start, trace


def measure():
    data = jobs()
    for case in data:
        for a in PAIRS:
            execute(case, a, audit=True)
    for name, ids in ORDERS.items():
        for i in range(len(PLANS)):
            block = {}
            for p in PLANS[i:] + PLANS[:i]:
                gc.collect()
                block[p] = run(data, ids, p)
            yield dict(schedule=name, block=block)


def report(records):
    for name, ids in ORDERS.items():
        ratios = {p: [] for p in PLANS}
        for i in range(len(PLANS)):
            row = next(records)
            block = row["block"]
            if row["schedule"] != name or tuple(block) != PLANS[i:] + PLANS[:i]:
                raise ValueError("schedule")
            best = min(block[p][0] for p in PAIRS)
            for p, (elapsed, trace) in block.items():
                if type(elapsed) is not int or elapsed <= 0:
                    raise ValueError("time")
                for j, (a, count) in zip(ids, trace, strict=True):
                    if a not in PAIRS or (p in PAIRS and a != p) or count != (96, 32)[j]:
                        raise ValueError("trace")
                ratios[p].append(elapsed / best)
        yield "|" + name + "|" + "|".join(f"{median(x):.3f}" for x in ratios.values()) + "|"
    if next(records, None) is not None:
        raise ValueError("extra records")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(*report(map(json.loads, RESULT.read_text().splitlines())), sep="\n")
    elif not sys.argv[1:]:
        for row in measure():
            print(json.dumps(row), flush=True)
    else:
        raise SystemExit("use --check or no arguments")
