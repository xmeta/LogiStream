"""Paired switch policies with identical RAM transfer and a separate phase grid."""
import json
import platform
import sys
from itertools import permutations
from random import Random
from statistics import median
from time import perf_counter_ns, process_time_ns

from reproduction.shadow_receipts_dev import (
    CAP, ROOT, SCOPE, SLOTS, ShadowTier, history, pool, preflight, streams,
)
from reproduction.transfer_cost import CostTier
from reproduction.transfer_split import SplitTier

ARMS = ("warm", "wait", "gap", "span", "split")


def make(arm, mode):
    if arm == "split":
        return SplitTier(**SCOPE, mode=mode)
    if arm in ("warm", "wait"):
        return ShadowTier(**SCOPE, mode=mode, warm=True, margin=SLOTS if arm == "wait" else 0)
    if arm in ("gap", "span"):
        return CostTier(**SCOPE, mode=mode, price_writes=arm == "span")
    raise ValueError("arm")


def run(seq, mode, arm):
    t = make(arm, mode)
    answers = []
    ticks = 0
    try:
        for case in seq:
            r = t.step(case, CAP, **SCOPE)
            history.require(0 <= r.used <= CAP and r.route in ("INITIAL", "RECHECKED"), "route")
            answers.append(r.decision)
            ticks += r.used
        history.require(not t._shelf.errors and t._shelf.reads == t.promotions, "storage")
        stats = dict(reads=t.promotions, writes=t._shelf.writes, switches=t.switches,
                     ticks=ticks)
        if isinstance(t, ShadowTier):
            stats.update(gaps=t.gaps, missed=t.missed, bonus=t.bonus)
        if isinstance(t, CostTier):
            stats.update(quotes=t.quotes, estimate=t.estimated_gaps, planned=t.estimated_writes,
                         transferred=t.switch_writes, advantages=t.advantages)
    finally:
        t.clear()
    return answers, stats


def validate(stats):
    for a in ("gap", "span"):
        s = stats[a]
        history.require(s["estimate"] == s["gaps"] and s["planned"] == s["transferred"]
                        and s["missed"] <= s["gaps"] <= (SLOTS-1)*s["switches"]
                        and s["advantages"] <= SLOTS*s["switches"], "transfer accounting")


def references(seq, mode):
    # The previous experiment checks against full evaluation and both
    # independently running controls. Compare exact per-request evidence.
    baseline = preflight(seq, mode)["warm"][0]
    refs = {a: run(seq, mode, a) for a in ARMS}
    for answers, _ in refs.values():
        for r, b in zip(answers, baseline, strict=True):
            history.require((r.status, r.reason, r.binding, r.allow, r.deny) ==
                            (b.status, b.reason, b.binding, b.allow, b.deny), "quality")
    validate({a: refs[a][1] for a in ARMS})
    return refs


def orders():
    order = list(permutations(ARMS))
    Random(551).shuffle(order)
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


def grid():
    # All overlaps of an 8-key phase with a 9-key phase. Vary duration
    # and whether the first phase returns. No timing, whole mode only.
    p = pool()
    a = p[:8]
    for overlap in range(9):
        b = a[:overlap] + p[9:18-overlap]
        for duration in range(8, 37):
            for back in (False, True):
                seq = a*2 + (b*4)[:duration] + (a*3 if back else [])
                yield overlap, duration, back, seq


def grid_row(overlap, duration, back, seq):
    stats = {a: ref[1] for a, ref in references(seq, "whole").items()}
    return dict(overlap=overlap, duration=duration, back=back, stats=stats)


def load(name):
    path = ROOT / "results" / f"transfer-{name}.jsonl"
    return list(map(json.loads, path.read_text().splitlines()))


def check(rows):
    for row, (name, mode, seq) in zip(rows, streams(), strict=True):
        refs = references(seq, mode)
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
        for arm in ("gap", "span", "split"):
            values.append("/".join(f"{median(b[arm][i]/b['wait'][i] for b in blocks):.3f}"
                                   for i in (0, 1)))
        yield "|" + "|".join(values) + "|"


if __name__ == "__main__":
    if sys.argv[1:] == ["--grid"]:
        for args in grid():
            print(json.dumps(grid_row(*args)), flush=True)
    elif sys.argv[1:] == ["--check"]:
        print(*check(load("cost")), sep="\n")
    elif sys.argv[1:] == ["--verify-grid"]:
        for row, args in zip(load("grid"), grid(), strict=True):
            history.require(row == grid_row(*args), "grid replay")
    else:
        data = list(streams())
        refs = [references(seq, mode) for _, mode, seq in data]
        for args, ref in zip(data, refs, strict=True):
            print(json.dumps(measure(*args, ref)), flush=True)
