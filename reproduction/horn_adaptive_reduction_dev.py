"""Paired fixed-rule experiment on conservative Horn reduction."""
import gc
import json
import platform
from statistics import median
import sys
from time import perf_counter_ns, process_time_ns

from reproduction.horn_adaptive_reduction import prepare
from reproduction.horn_backbone import Shortcuts
from reproduction.horn_backbone_dev import fixture as prior, NAMES as OLD
from reproduction.horn_cdph_dev import ROOT, fingerprint
from reproduction.horn_version_scc import Session as Original
from reproduction.horn_budget_solver import Query, oracle
from reproduction.horn_original_check import check_original

NAMES = (*OLD, "late", "mixed")
ARMS = ("original", "forward", "prefix", "spread")
RESULT = ROOT / "results/horn-adaptive-reduction-dev.jsonl"


def fixture(name):
    if name in OLD:
        return prior(name)
    rules, goal, inputs, edits = prior("joint")
    essential, *_ = prior("essential")
    if name == "mixed":
        # Different conclusions need different choices within one rule set.
        rules = tuple(r for r in rules if r[0] < 24 or r[0] == goal) + tuple(
            r for r in essential if 24 <= r[0] < 28)
    else:
        # Put eight independent triples before the redundant triples of each head.
        rules = tuple(r for h in range(20, 28) for r in (
            tuple(r for r in essential if r[0] == h and len(r[1]) == 3)[:8]
            + tuple(r for r in rules if r[0] == h))) + rules[-1:]
    return rules, goal, inputs, edits


def run(case, arm, audit=False):
    rules, goal, inputs, edits = case
    if arm == "original":
        t = Original(rules, inputs)
    elif arm == "forward":
        t = Shortcuts(rules, inputs)
    else:
        t = prepare(rules, inputs, revisions=len(edits), spread=arm == "spread")
    checks = scans = yes = 0
    facts = set()
    for version, batch in enumerate(edits, 1):
        a = t.ask(batch, goal)
        if a.status == "UNKNOWN":
            raise ValueError("incomplete")
        yes += a.status == "VERIFIED"
        scans += t.scanned
        checks += a.check_ticks
        if audit:
            for x in batch:
                facts.symmetric_difference_update((x,))
            q = Query(frozenset(facts), rules, goal)
            positive = oracle(q)
            if (a.version != version or facts != t.snapshot.facts
                    or positive != (a.status == "VERIFIED")
                    or check_original(q, positive, a.certificate, 10**9)[0] != a.status):
                raise ValueError("evidence")
    return dict(yes=yes, scans=scans, checks=checks, largest=max(map(len, t.groups)),
                retained=sum(map(len, t.ids)))


def orders():
    for reverse in (False, True):
        for i in range(len(ARMS)):
            seq = ARMS[i:] + ARMS[:i]
            yield seq[::-1] if reverse else seq


def measure(name):
    case = fixture(name)
    stats = {a: run(case, a, True) for a in ARMS}
    blocks = []
    for order in orders():
        block = {}
        for arm in order:
            gc.collect()
            start, cpu = perf_counter_ns(), process_time_ns()
            actual = run(case, arm)
            elapsed = process_time_ns() - cpu
            block[arm] = [perf_counter_ns()-start, elapsed]
            if actual != stats[arm]:
                raise ValueError("unstable")
        blocks.append(block)
    return dict(name=name, python=platform.python_version(), machine=platform.machine(),
                sha256=fingerprint(case), stats=stats, wall_cpu_ns=blocks)


def report(rows):
    for name, r in zip(NAMES, rows, strict=True):
        case = fixture(name)
        if (name != r["name"] or fingerprint(case) != r["sha256"]
                or r["stats"] != {a: run(case, a, True) for a in ARMS}):
            raise ValueError("record")
        blocks = r["wall_cpu_ns"]
        for order, b in zip(orders(), blocks, strict=True):
            if tuple(b) != order or any(len(p) != 2 or min(p) <= 0 for p in b.values()):
                raise ValueError("timing")
        s = r["stats"]
        values = [name, *(str(s[a]["retained"]) for a in ARMS)]
        values.extend(f"{median(b[a][0] for b in blocks)/1e6:.2f}" for a in ARMS)
        values.extend(f"{median(b[a][0]/b['original'][0] for b in blocks):.2f}" for a in ARMS[1:])
        yield "|"+"|".join(values)+"|"


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(*report(map(json.loads, RESULT.read_text().splitlines())), sep="\n")
    elif not sys.argv[1:]:
        for name in NAMES:
            print(json.dumps(measure(name)), flush=True)
    else:
        raise SystemExit("use --check or no arguments")
