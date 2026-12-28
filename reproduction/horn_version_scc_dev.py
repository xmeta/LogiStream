"""Paired construction, revision, proof extraction and checking on cyclic Horn inputs."""
import gc
import json
from itertools import combinations
import platform
from statistics import median
import sys
from time import perf_counter_ns, process_time_ns

from reproduction.horn_cdph import checked, rebuild
from reproduction.horn_cdph_dev import ROOT, fingerprint
from reproduction.horn_budget_solver import Query, oracle
from reproduction.horn_original_check import check_original
from reproduction.horn_version_scc import Session

NAMES = ("local", "rotate", "cascade", "skew", "dense", "giant")
ARMS = ("direct", "full", "local")
RESULT = ROOT / "results/horn-version-scc-dev.jsonl"


def fixture(name):
    size = 256 if name == "giant" else 8
    starts = tuple(range(0, 256, size))
    rules = [(a+i, (a+(i-1) % size,)) for a in starts for i in range(size)]
    if name == "cascade":
        rules.extend((a, (a-1,)) for a in starts[1:])
        rules.append((256, (255,)))
    else:
        rules.extend((256, (a+size-1,)) for a in starts)
    if name in ("skew", "dense"):
        # Distinct three-premise rules concentrated in the edited ring.
        rules.extend((h, (x, y, z)) for h in range(8) for x in range(8)
                     for y in range(x+1, 8) for z in range(y+1, 8))
        if name == "dense":
            rules.extend((h, body) for h in range(8) for body in combinations(range(8), 4))
    if name == "rotate":
        changes = [(0,)] + [((i-1) % size, i % size) for i in range(1, 96)]
    elif name == "local":
        changes = [(starts[(i//2) % len(starts)],) for i in range(96)]
    else:
        changes = [(0,)]*96
    return tuple(rules), 256, tuple(range(256)), tuple(changes)


def run(case, arm, audit=False):
    rules, goal, inputs, changes = case
    t = None if arm == "direct" else Session(rules, inputs, full=arm == "full")
    facts = frozenset()
    yes = checks = visited = scanned = peak = 0
    for i, edits in enumerate(changes, 1):
        if audit or t is None:
            facts = facts.symmetric_difference(edits)
            q = Query(facts, rules, goal)
        if t is None:
            answer = checked(q, i, *rebuild(q), 10**9)
        else:
            answer = t.ask(edits, goal)
            if i > 1:
                visited += t.visited
                scanned += t.scanned
                peak = max(peak, t.visited)
        if answer.status not in ("VERIFIED", "NONDERIVED"):
            raise ValueError("incomplete")
        yes += answer.status == "VERIFIED"
        checks += answer.check_ticks
        if audit:
            positive = oracle(q)
            if (answer.version != i or (answer.status == "VERIFIED") != positive
                    or check_original(q, positive, answer.certificate, 10**9)[0] != answer.status
                    or t is not None and t.snapshot.facts != facts):
                raise ValueError("semantic mismatch")
    result = dict(yes=yes, checks=checks)
    if t is not None:
        result.update(groups=len(t.groups), largest=max(map(len, t.groups)),
                      visits=visited, scans=scanned, peak=peak)
    return result


def orders():
    for _ in range(2):
        for rev in (False, True):
            for i in range(len(ARMS)):
                order = ARMS[i:] + ARMS[:i]
                yield order[::-1] if rev else order


def measure(name):
    case = fixture(name)
    stats = {a: run(case, a, True) for a in ARMS}
    blocks = []
    for order in orders():
        block = {}
        for a in order:
            gc.collect()
            start, cpu = perf_counter_ns(), process_time_ns()
            actual = run(case, a)
            ns = process_time_ns() - cpu
            block[a] = [perf_counter_ns()-start, ns]
            if actual != stats[a]:
                raise ValueError("unstable")
        blocks.append(block)
    return dict(name=name, python=platform.python_version(), machine=platform.machine(),
                sha256=fingerprint(case), stats=stats, wall_cpu_ns=blocks)


def report(rows):
    for name, row in zip(NAMES, rows, strict=True):
        case = fixture(name)
        if (row["name"] != name or row["sha256"] != fingerprint(case)
                or row["stats"] != {a: run(case, a, True) for a in ARMS}):
            raise ValueError("record")
        b = row["wall_cpu_ns"]
        for order, block in zip(orders(), b, strict=True):
            if tuple(block) != order or any(len(p) != 2 or min(p) <= 0 for p in block.values()):
                raise ValueError("timing")
        s, f = row["stats"]["local"], row["stats"]["full"]
        values = [name, f"{s['largest']/257:.1%}", f"{s['peak']/s['groups']:.1%}",
                  f"{s['scans']/f['scans']:.1%}"]
        values.extend(f"{median(x[a][0] for x in b)/1e6:.2f}" for a in ARMS)
        values.extend(f"{median(x['local'][0]/x[a][0] for x in b):.2f}" for a in ARMS[:2])
        yield "|" + "|".join(values) + "|"


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(*report(map(json.loads, RESULT.read_text().splitlines())), sep="\n")
    elif not sys.argv[1:]:
        for name in NAMES:
            print(json.dumps(measure(name)), flush=True)
    else:
        raise SystemExit("use --check or no arguments")
