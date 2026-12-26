"""Paired admission experiment. Start each stream with an empty bank."""
import json
import platform
from dataclasses import replace
from itertools import permutations
from random import Random
from statistics import median
from time import perf_counter_ns, process_time_ns

from reproduction.recheck_admission_dev import CAP, describe, form, history, inputs, profile
from reproduction.recheck_bypass import Bank

ARMS = ("fresh", "lru", "consecutive", "alternate")
REPEATS = 4
SCOPE = dict(stream="local", principal="development")


def cells():
    for name, mode, specs, expected in inputs():
        yield name, mode, specs, expected
        if name == "D_cycle5":
            for series, order in (
                ("E_new_hot", [0, 1, 2, 3] + [4] * 8),
                ("F_interleaved", [0, 1, 2, 3] + [4, 3] * 8),
                ("G_cycle5", list(range(5)) * 8),
            ):
                yield series, mode, [specs[i] for i in order], [expected[i] for i in order]


def run(specs, mode, arm, factory=Bank):
    bank = None if arm == "fresh" else factory(mode=mode, policy=arm, **SCOPE)
    answers = []
    ticks = checks = 0
    for spec in specs:
        case = form(spec)
        if bank is None:
            answer = profile.evaluate(case, CAP, mode=mode)
            used = answer.used
        else:
            result = bank.step(case, CAP, **SCOPE)
            answer = result.decision
            used = result.used
            checks += int(result.route == "RECHECKED")
        history.require(0 <= used <= CAP, "shared cap")
        ticks += used
        answers.append(answer)
    return answers, dict(ticks=ticks, checked=checks)


def preflight(specs, mode, expected, arms=ARMS, factory=Bank):
    outputs = {arm: run(specs, mode, arm, factory) for arm in arms}
    fresh = outputs["fresh"][0]
    history.require(list(map(describe, fresh)) == expected, "pinned baseline")
    for answers, _ in outputs.values():
        for answer, target in zip(answers, fresh, strict=True):
            history.require(replace(answer, used=target.used) == target, "changed evidence")
    return outputs


def orders(arms=ARMS):
    order = list(permutations(arms))
    Random(540).shuffle(order)
    return order


def measure(name, mode, specs, reference, factory=Bank):
    blocks = []
    for order in orders(reference):
        block = {}
        for arm in order:
            start = perf_counter_ns()
            cpu = process_time_ns()
            values = [run(specs, mode, arm, factory) for _ in range(REPEATS)]
            elapsed = process_time_ns() - cpu
            block[arm] = [perf_counter_ns() - start, elapsed]
            history.require(all(v == reference[arm] for v in values), "timed output")
            del values
        blocks.append(block)
    return dict(series=name, mode=mode, requests=len(specs), repeats=REPEATS,
                stats={k: v[1] for k, v in reference.items()},
                python=platform.python_version(), wall_cpu_ns=blocks)


def verify(rows, cases=None, arms=ARMS, factory=Bank):
    for row, (name, mode, specs, expected) in zip(rows, cells() if cases is None else cases, strict=True):
        ref = preflight(specs, mode, expected, arms, factory)
        history.require((row["series"], row["mode"], row["requests"], row["repeats"])
                        == (name, mode, len(specs), REPEATS)
                        and row["stats"] == {k: v[1] for k, v in ref.items()}, "cell")
        for block, order in zip(row["wall_cpu_ns"], orders(arms), strict=True):
            history.require(tuple(block) == order, "order")
            for pair in block.values():
                history.require(len(pair) == 2 and all(type(x) is int and x > 0 for x in pair),
                                "timing pair")


def ratios(row, arm, base="lru"):
    return [median(block[arm][i] / block[base][i] for block in row["wall_cpu_ns"])
            for i in (0, 1)]


if __name__ == "__main__":
    cases = list(cells())
    refs = [preflight(specs, mode, expected) for _, mode, specs, expected in cases]
    for (name, mode, specs, _), ref in zip(cases, refs, strict=True):
        print(json.dumps(measure(name, mode, specs, ref)), flush=True)
