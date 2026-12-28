"""Paired process-local spill experiment, including file creation and close."""
import json
import platform
import sys
from dataclasses import replace
from itertools import permutations
from random import Random
from statistics import median
from time import perf_counter_ns, process_time_ns

from reproduction.evidence_spill import Tier
from reproduction.recheck_admission_dev import CAP, ROOT, form, history, inputs, profile
from reproduction.recheck_bypass_dev import SCOPE

ARMS = ("ram4", "ram8", "scan", "index", "defer")
REPEATS = 1


def keys():
    specs = next(s for n, _, s, _ in inputs() if n.startswith("D_"))
    first = list(map(form, specs[:5]))
    human = "NCBITaxon:9606"
    return first + [replace(first[0], organism=human),
                    replace(first[3], organism=human),
                    replace(first[4], organism=human),
                    replace(first[3], schema="5.2.0")]


def cases():
    pool = keys()
    for name, order in (
        ("four", list(range(4)) * 10),
        ("five", list(range(5)) * 8),
        ("eight", list(range(8)) * 5),
        ("nine", list(range(9)) * 5),
        ("shift", list(range(5)) * 4 + list(range(4, 9)) * 4),
        ("mixed", [0, 1, 2, 3, 4, 0, 1, 5, 6, 7, 0, 1, 8, 2, 3, 0] * 3),
    ):
        for mode in profile.MODES:
            yield name, mode, [pool[i] for i in order]


def run(seq, mode, arm):
    tier = Tier(**SCOPE, policy=arm, mode=mode)
    answers = []
    checks = ticks = 0
    try:
        for case in seq:
            result = tier.step(case, CAP, **SCOPE)
            history.require(result.used <= CAP and result.route in ("INITIAL", "RECHECKED"),
                            "unplanned fallback or cost")
            answers.append(result.decision)
            checks += result.recheck_calls
            ticks += result.used
    finally:
        tier.clear()
    shelf = tier._shelf
    history.require(not shelf or not shelf.errors, "storage error")
    return answers, dict(ticks=ticks, checks=checks, cold=tier.promotions,
                         reads=shelf.reads if shelf else 0, writes=shelf.writes if shelf else 0)


def preflight(seq, mode):
    fresh = [profile.evaluate(case, CAP, mode=mode) for case in seq]
    refs = {arm: run(seq, mode, arm) for arm in ARMS}
    for answers, _ in refs.values():
        for target, actual in zip(fresh, answers, strict=True):
            history.require(target.status != "UNKNOWN" and replace(actual, used=target.used) == target,
                            "changed answer or evidence")
    a, b = refs["scan"], refs["index"]
    history.require(a[0] == b[0] and dict(a[1], reads=b[1]["reads"]) == b[1]
                    and b[1]["reads"] == b[1]["cold"], "index changed retrieval")
    history.require(refs["defer"][1]["reads"] == refs["defer"][1]["cold"], "extra read")
    return refs


def orders():
    result = list(permutations(ARMS))
    Random(546).shuffle(result)
    return result


def measure(name, mode, seq, refs):
    blocks = []
    for order in orders():
        block = {}
        for arm in order:
            start, cpu = perf_counter_ns(), process_time_ns()
            values = [run(seq, mode, arm) for _ in range(REPEATS)]
            elapsed = process_time_ns() - cpu
            block[arm] = [perf_counter_ns() - start, elapsed]
            history.require(all(v == refs[arm] for v in values), "timed replay")
            del values
        blocks.append(block)
    return dict(series=name, mode=mode, requests=len(seq), repeats=REPEATS,
                python=platform.python_version(), stats={a: refs[a][1] for a in ARMS},
                wall_cpu_ns=blocks)


def check(rows):
    for row, (name, mode, seq) in zip(rows, cases(), strict=True):
        refs = preflight(seq, mode)
        history.require((row["series"], row["mode"], row["requests"], row["repeats"])
                        == (name, mode, len(seq), REPEATS)
                        and row["stats"] == {a: refs[a][1] for a in ARMS}, "cell")
        blocks = row["wall_cpu_ns"]
        for block, order in zip(blocks, orders(), strict=True):
            history.require(tuple(block) == order, "order")
            for pair in block.values():
                history.require(len(pair) == 2 and all(type(x) is int and x > 0 for x in pair),
                                "timing pair")
        values = [name, mode]
        for arm in ARMS:
            s = row["stats"][arm]
            values.append(f"{s['checks']}/{s['ticks']}")
        for arm, base in (("index", "ram4"), ("index", "ram8"), ("index", "scan"),
                          ("defer", "ram4")):
            values.append("/".join(f"{median(b[arm][i]/b[base][i] for b in blocks):.3f}"
                                   for i in (0, 1)))
        yield "|" + "|".join(values) + "|"


def load():
    return list(map(json.loads, (ROOT / "results/evidence-spill.jsonl").read_text().splitlines()))


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(*check(load()), sep="\n")
    else:
        data = list(cases())
        references = [preflight(seq, mode) for _, mode, seq in data]
        for args, ref in zip(data, references, strict=True):
            print(json.dumps(measure(*args, ref)), flush=True)
