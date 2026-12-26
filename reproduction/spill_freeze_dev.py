"""Compare cold write admission with fixed and changing working sets."""
import json
import platform
import sys
from dataclasses import replace
from itertools import permutations, product
from random import Random
from statistics import median
from time import perf_counter_ns, process_time_ns

from reproduction.evidence_spill_dev import CAP, ROOT, SCOPE, Tier, history, keys, profile
from reproduction.spill_freeze import FreezeTier, RefillTier

ARMS = ("ram8", "index", "defer", "freeze", "refill")


def pool():
    first = keys()
    extra = []
    for schema, org, presence, value, availability in product(
            ("5.2.0", "7.1.0"), (None, "NCBITaxon:6239", "NCBITaxon:9606"),
            profile.Presence, (None, "PATO:0000383", "PATO:0000384", "unknown"),
            profile.Availability):
        case = profile.FieldInput(schema, "tissue", org, presence, value, availability, True)
        if case not in first and profile.evaluate(case, CAP).status != "UNKNOWN":
            extra.append(case)
    history.require(len(extra) >= 9, "disjoint control")
    return first + extra[:9]


def cases():
    p = pool()
    for name, seq in (
        ("eight", p[:8] * 5),
        ("nine", p[:9] * 5),
        ("grow", p[:8] * 5 + p[:9] * 5),
        ("return", p[:8] * 5 + p[:9] * 5 + p[:8] * 5),
        ("replace8", p[:8] * 5 + p[9:17] * 5),
        ("replace9", p[:8] * 5 + p[9:] * 5),
        ("scan18", p[:8] * 5 + p * 3),
        ("burst", p[:8] * 5 + p[9:17] + p[:8] * 5),
        ("mixed", [p[i] for i in (0, 1, 2, 3, 4, 0, 1, 5, 6, 7, 0, 1, 8, 2, 3, 0)] * 3),
    ):
        for mode in profile.MODES:
            yield name, mode, seq


def run(seq, mode, arm):
    if arm in ("freeze", "refill"):
        t = (FreezeTier if arm == "freeze" else RefillTier)(**SCOPE, mode=mode)
    else:
        t = Tier(**SCOPE, mode=mode, policy=arm)
    answers = []
    ticks = checks = 0
    try:
        for case in seq:
            r = t.step(case, CAP, **SCOPE)
            history.require(0 <= r.used <= CAP and r.route in ("INITIAL", "RECHECKED"), "budget/route")
            answers.append(r.decision)
            ticks += r.used
            checks += r.recheck_calls
    finally:
        t.clear()
    s = t._shelf
    history.require(not s or (s.errors == 0 and s.reads == t.promotions), "file error")
    return answers, dict(ticks=ticks, checks=checks, reads=t.promotions,
                         writes=s.writes if s else 0, refills=getattr(t, "refills", 0))


def preflight(seq, mode):
    fresh = [profile.evaluate(c, CAP, mode=mode) for c in seq]
    refs = {arm: run(seq, mode, arm) for arm in ARMS}
    for answers, _ in refs.values():
        for a, b in zip(answers, fresh, strict=True):
            history.require(b.status != "UNKNOWN" and replace(a, used=b.used) == b, "quality")
    return refs


def orders():
    result = list(permutations(ARMS))
    Random(549).shuffle(result)
    return result


def measure(name, mode, seq, refs):
    blocks = []
    for order in orders():
        block = {}
        for arm in order:
            start, cpu = perf_counter_ns(), process_time_ns()
            value = run(seq, mode, arm)
            elapsed = process_time_ns() - cpu
            block[arm] = [perf_counter_ns() - start, elapsed]
            history.require(value == refs[arm], "timed output")
            del value
        blocks.append(block)
    return dict(series=name, mode=mode, requests=len(seq), python=platform.python_version(),
                stats={a: refs[a][1] for a in ARMS}, wall_cpu_ns=blocks)


def check(rows):
    for row, (name, mode, seq) in zip(rows, cases(), strict=True):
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
            stats = row["stats"][arm]
            values.append(f"{stats['checks']}/{stats['ticks']}")
        for arm, base in (("freeze", "defer"), ("refill", "defer"), ("refill", "ram8")):
            values.append("/".join(f"{median(b[arm][i]/b[base][i] for b in blocks):.3f}"
                                   for i in (0, 1)))
        yield "|" + "|".join(values) + "|"


def load():
    return list(map(json.loads, (ROOT / "results/spill-freeze.jsonl").read_text().splitlines()))


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(*check(load()), sep="\n")
    else:
        data = list(cases())
        refs = [preflight(seq, mode) for _, mode, seq in data]
        for args, ref in zip(data, refs, strict=True):
            print(json.dumps(measure(*args, ref)), flush=True)
