"""Paired fixed-rule experiment on conservative Horn reduction."""
import gc
import json
from itertools import combinations
import platform
from statistics import median
import sys
from time import perf_counter_ns, process_time_ns

from reproduction.horn_backbone import Session, Shortcuts
from reproduction.horn_cdph_dev import ROOT, fingerprint
from reproduction.horn_version_scc import Session as Original
from reproduction.horn_version_scc_dev import fixture as prior, NAMES as OLD
from reproduction.horn_budget_solver import Query, oracle
from reproduction.horn_original_check import check_original

NAMES = (*OLD, "bridges", "joint", "essential", "cold", "shortcut")
ARMS = ("original", "unary", "forward", "shortcut")
RESULT = ROOT / "results/horn-backbone-dev.jsonl"


def fixture(name):
    if name == "shortcut":
        rules = [(64, (0, j)) for j in range(65, 73)]
        rules.extend((x+1, (x,)) for x in range(64))
        return tuple(rules), 64, (0, *range(65, 73)), ((0, 65), (0, 65))*48
    if name in OLD:
        return prior(name)
    if name in ("bridges", "cold"):
        rules, goal, inputs, edits = prior("local")
        links = tuple((i, ((i-8) % 256, i+j)) for i in range(0, 256, 8)
                      for j in range(8))
        return rules + links, goal, inputs, edits[:1] if name == "cold" else edits
    # Each head has eight independent two-input justifications. Additional
    # triples are either dominated by a pair or independent of all pairs.
    pairs = [(2*j, 2*j+1) for j in range(8)]
    triples = [(a, b, 16+j) for a, b in pairs for j in range(4)] if name == "joint" else [
        (a, b, 16+j) for a, b in combinations(range(0, 8, 2), 2) for j in range(4)]
    rules = [(h, body) for h in range(20, 28) for body in pairs + triples]
    rules.append((28, tuple(range(20, 28))))
    return tuple(rules), 28, tuple(range(20)), ((0, 1), (1, 2, 16), (0, 2, 16))*32


def run(case, arm, audit=False):
    rules, goal, inputs, edits = case
    if arm == "original":
        t = Original(rules, inputs)
    elif arm == "shortcut":
        t = Shortcuts(rules, inputs)
    else:
        t = Session(rules, inputs, forward=arm == "forward")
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
        values = [name, *(str(s[a]["retained"]) for a in ARMS[:3])]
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
