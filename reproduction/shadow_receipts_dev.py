"""Online receipt selection. Keep virtual counters separate from realized costs."""
import json
import platform
import sys
from dataclasses import replace
from itertools import permutations
from random import Random
from statistics import median
from time import perf_counter_ns, process_time_ns

from reproduction.shadow_receipts import ShadowTier, SLOTS
from reproduction.spill_freeze import FreezeTier, RefillTier
from reproduction.spill_freeze_dev import CAP, ROOT, SCOPE, cases, history, pool, profile

ARMS = ("freeze", "refill", "leader", "margin", "warm")


def streams():
    yield from cases()
    p = pool()
    a, b = p[:8], p[9:]
    for name, seq in (("oscillate", a*2 + b*2 + a*3 + b*3 + a*3),
                      ("periodic", (a*2 + b*2)*6)):
        for mode in profile.MODES:
            yield name, mode, seq


def run(seq, mode, arm):
    if arm in ("freeze", "refill"):
        t = (FreezeTier if arm == "freeze" else RefillTier)(**SCOPE, mode=mode)
    else:
        t = ShadowTier(**SCOPE, mode=mode, margin=SLOTS if arm == "margin" else 0,
                       warm=arm == "warm")
    answers = []
    ticks = checks = 0
    try:
        for case in seq:
            r = t.step(case, CAP, **SCOPE)
            history.require(0 <= r.used <= CAP and r.route in ("INITIAL", "RECHECKED"), "route")
            answers.append(r.decision)
            ticks += r.used
            checks += r.recheck_calls
        stats = dict(ticks=ticks, checks=checks, reads=t._shelf.reads,
                     writes=t._shelf.writes, errors=t._shelf.errors)
        if isinstance(t, ShadowTier):
            stats.update(predictions=[m.hits for m in t.models], switches=t.switches,
                         selected=t.selected, missed=t.missed, bonus=t.bonus, gaps=t.gaps)
    finally:
        t.clear()
    return answers, stats


def preflight(seq, mode):
    fresh = [profile.evaluate(c, CAP, mode=mode) for c in seq]
    refs = {a: run(seq, mode, a) for a in ARMS}
    baseline = [refs[a][1]["reads"] for a in ARMS[:2]]
    for answers, s in refs.values():
        history.require(not s["errors"], "storage failure")
        for actual, expected in zip(answers, fresh, strict=True):
            history.require(expected.status != "UNKNOWN" and
                            replace(actual, used=expected.used) == expected, "quality")
        if "predictions" in s:
            history.require(s["predictions"] == baseline and
                            s["reads"] == s["selected"] - s["missed"] + s["bonus"]
                            and s["missed"] <= s["gaps"] <= (SLOTS - 1) * s["switches"], "materialization")
    return refs


def orders():
    order = list(permutations(ARMS))
    Random(550).shuffle(order)
    return order


def measure(name, mode, seq, refs):
    blocks = []
    for order in orders():
        block = {}
        for arm in order:
            start, cpu = perf_counter_ns(), process_time_ns()
            result = run(seq, mode, arm)
            elapsed = process_time_ns() - cpu
            block[arm] = [perf_counter_ns() - start, elapsed]
            history.require(result == refs[arm], "timed replay")
            del result
        blocks.append(block)
    return dict(series=name, mode=mode, requests=len(seq), python=platform.python_version(),
                stats={a: refs[a][1] for a in ARMS}, wall_cpu_ns=blocks)


def load():
    return list(map(json.loads, (ROOT / "results/shadow-receipts.jsonl").read_text().splitlines()))


def check(rows):
    for row, (name, mode, seq) in zip(rows, streams(), strict=True):
        refs = preflight(seq, mode)
        history.require((row["series"], row["mode"], row["requests"]) == (name, mode, len(seq))
                        and row["stats"] == {a: refs[a][1] for a in ARMS}, "cell")
        blocks = row["wall_cpu_ns"]
        for block, order in zip(blocks, orders(), strict=True):
            history.require(tuple(block) == order, "order")
            for pair in block.values():
                history.require(len(pair) == 2 and all(type(x) is int and x > 0 for x in pair), "time")
        values = [name, mode]
        for arm in ARMS:
            s = row["stats"][arm]
            values.append(f"{s['reads']}/{s['writes']}/{s['ticks']}")
        for arm in ARMS[2:]:
            values.append("/".join(f"{median(b[arm][i]/b['freeze'][i] for b in blocks):.3f}"
                                   for i in (0, 1)))
        yield "|" + "|".join(values) + "|"


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(*check(load()), sep="\n")
    else:
        data = list(streams())
        refs = [preflight(seq, mode) for _, mode, seq in data]
        for args, ref in zip(data, refs, strict=True):
            print(json.dumps(measure(*args, ref)), flush=True)
