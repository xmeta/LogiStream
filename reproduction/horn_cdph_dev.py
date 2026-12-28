"""Paired lifecycle pilot for fixed-rule, single-goal Horn streams (Linux)."""
from collections import Counter
import gc
import hashlib
import json
import os
from pathlib import Path
import platform
from random import Random
from statistics import median
import subprocess
import sys
from time import perf_counter_ns, process_time_ns
import tracemalloc

from reproduction.horn_alternatives import RULES, CASES
from reproduction.horn_budget_solver import Query, oracle
from reproduction.horn_cdph import Session, checked, rebuild
from reproduction.horn_delta import Session as Delta
from reproduction.horn_original_check import check_original

BASE = "c476a2753bc1b9e7a069ab35ec0be6b91da229fc"
ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/horn-cdph-dev.jsonl"
ARMS = ("rebuild", "warm", "repair", "cdph", "cdph8", "factor", "compact")
LIMIT = 10**9
WIDTHS, WORK = {"cdph": 4, "cdph8": 8, "factor": 4, "compact": 4}, 10000
NAMES = ("withdraw", "chain", "four", "cycle", "wide", "product", "product32", "short", "mixed")


def fixture(name):
    # No future edit is used to discover the input vocabulary.
    if name == "withdraw":
        rules, goal, inputs, pattern = RULES, 8, range(5), CASES["withdraw"]
    elif name in ("chain", "short"):
        rules = tuple((i, (i-1,)) for i in range(1, 65))
        goal, inputs, pattern = 64, (0, 99), ((0,), (0, 99), (), (0,))
    elif name in ("four", "wide"):
        n = 4 if name == "four" else 5
        rules = tuple((i + 10, (i, 9)) for i in range(n))
        rules += tuple((20, (10+i,)) for i in range(n))
        goal, inputs, pattern = 20, (*range(n), 9), [(i, 9) for i in range(n)]
    elif name == "cycle":
        rules = tuple((i, ((i-1) % 64,)) for i in range(64))
        goal, inputs, pattern = 63, (0, 32), ((0,), (), (32,), (), (0, 32))
    elif name in ("product", "product32"):
        n = 8 if name == "product" else 32
        rules = tuple((100+i//2, (i,)) for i in range(2*n))
        rules += ((200, tuple(range(100, 100+n))),)
        goal, inputs, pattern = 200, range(2*n), (range(0, 2*n, 2), (), range(1, 2*n, 2))
    elif name == "mixed":
        rng = Random(566)
        rules = tuple((rng.randrange(12, 64), tuple(rng.sample(range(64), 2)))
                      for _ in range(120))
        goal, inputs = 63, range(12)
        pattern = [rng.sample(inputs, rng.randrange(13)) for _ in range(96)]
    else:
        raise ValueError(name)
    facts = set()
    batches = []
    for i in range(2 if name == "short" else 384):
        new = set(pattern[i % len(pattern)])
        batches.append(tuple(sorted(new ^ facts)))
        facts = new
    return rules, goal, tuple(inputs), tuple(batches)


def execute(case, arm, audit=False):
    rules, goal, inputs, batches = case
    session = None
    if arm in WIDTHS:
        session = Session(rules, goal, inputs, (), width=WIDTHS[arm], work=WORK,
                          factor=arm in ("factor", "compact"), compact=arm == "compact")
    elif arm in ("warm", "repair"):
        session = Delta(rules, goal, (), arm)
    elif arm != "rebuild":
        raise ValueError(arm)
    facts, expected = set(), set()
    counts = Counter()
    for version, edits in enumerate(batches, 1):
        if arm in WIDTHS:
            ans = session.ask(edits, check_cap=LIMIT)
            status, cert = ans.status, ans.certificate
        elif arm == "rebuild":
            for atom in edits:
                facts.symmetric_difference_update((atom,))
            q = Query(frozenset(facts), rules, goal)
            ans = checked(q, version, *rebuild(q), LIMIT)
            status, cert = ans.status, ans.certificate
        else:
            status, cert, _, _ = session.ask(edits, LIMIT)
        if status not in ("NONDERIVED", "VERIFIED"):
            raise ValueError("incomplete coverage")
        counts[status] += 1
        if audit:
            for atom in edits:
                expected.symmetric_difference_update((atom,))
            q = Query(frozenset(expected), rules, goal)
            positive = oracle(q)
            if (session is not None and session.facts != expected
                    or arm in WIDTHS and ans.version != version
                    or status != ("VERIFIED" if positive else "NONDERIVED")
                    or check_original(q, positive, cert, LIMIT)[0] != status):
                raise ValueError("semantic or certificate mismatch")
            counts["proof_ids" if positive else "cut_atoms"] += len(cert)
    return dict(counts), session.fallback if arm in WIDTHS else None


def orders():
    for reverse in (False, True):
        for i in range(len(ARMS)):
            order = ARMS[i:] + ARMS[:i]
            yield order[::-1] if reverse else order


def memory(name, arm):
    case = fixture(name)
    gc.collect()
    tracemalloc.start()
    execute(case, arm)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return peak


def fingerprint(case):
    return hashlib.sha256(json.dumps(case, separators=(",", ":")).encode()).hexdigest()


def preflight(case):
    return {a: execute(case, a, True) for a in ARMS}


def measure(name):
    case = fixture(name)
    audit = preflight(case)
    # Fresh interpreter per cell, separate from timing and tracemalloc.
    mem = {}
    for a in ARMS:
        cmd = [sys.executable, "-m", "reproduction.horn_cdph_dev"]
        mem[a] = [int(subprocess.check_output(cmd + [flag, name, a]))
                  for flag in ("--rss", "--heap")]
    refs = {a: execute(case, a) for a in ARMS}
    blocks = []
    for order in orders():
        block = {}
        for arm in order:
            gc.collect()
            wall, cpu = perf_counter_ns(), process_time_ns()
            value = execute(case, arm)
            elapsed = process_time_ns() - cpu
            block[arm] = [perf_counter_ns() - wall, elapsed]
            if value != refs[arm]:
                raise ValueError("unstable run")
        blocks.append(block)
    return dict(name=name, sha256=fingerprint(case), requests=len(case[3]),
                audit=audit, rss_kib_heap_bytes=mem, wall_cpu_ns=blocks)


def manifest():
    paths = ("reproduction/horn_cdph.py", "reproduction/horn_cdph_dev.py",
             "reproduction/horn_delta.py", "reproduction/horn_reserve.py",
             "reproduction/horn_budget_solver.py", "reproduction/horn_original_check.py",
             "reproduction/horn_alternatives.py", "logistream/core/_horn_original_evidence.py")
    return dict(base=BASE, widths=WIDTHS, work=WORK, python=sys.version,
                machine=platform.machine(), platform=platform.platform(), threads=1,
                cpu=next(x.split(":")[-1].strip() for x in Path("/proc/cpuinfo").read_text()
                         .splitlines() if x.startswith("model name")),
                hashseed=os.environ.get("PYTHONHASHSEED"),
                sources={p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths})


def report(rows):
    for name, r in zip(NAMES, rows, strict=True):
        case = fixture(name)
        if (r["name"] != name or r["sha256"] != fingerprint(case)
                or r["requests"] != len(case[3])
                or r["audit"] != json.loads(json.dumps(preflight(case)))):
            raise ValueError("record")
        for order, block in zip(orders(), r["wall_cpu_ns"], strict=True):
            if tuple(block) != order or any(len(pair) != 2 or any(type(x) is not int or x <= 0
                                            for x in pair) for pair in block.values()):
                raise ValueError("timing")
        mem = r["rss_kib_heap_bytes"]
        if set(mem) != set(ARMS) or any(len(p) != 2 or min(p) <= 0 for p in mem.values()):
            raise ValueError("memory")
        blocks = r["wall_cpu_ns"]
        times = [f"{median(b[a][0] for b in blocks)/1e6:.3f}" for a in ARMS]
        ratios = [f"{median(b['cdph'][0]/b[a][0] for b in blocks):.2f}"
                  for a in ("rebuild", "repair")]
        ratios.append(f"{median(b['factor'][0]/b['rebuild'][0] for b in blocks):.2f}")
        ratios.append(f"{median(b['compact'][0]/b['rebuild'][0] for b in blocks):.2f}")
        sizes = [f"{mem['compact'][i]/mem['rebuild'][i]:.2f}" for i in (0, 1)]
        yield "|"+"|".join([name, *times, *ratios, *sizes, r["audit"]["cdph"][1] or "—"])+"|"


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        meta, *data = map(json.loads, RESULT.read_text().splitlines())
        current = manifest()
        for key in ("sources", "widths", "work", "base"):
            if current[key] != meta[key]:
                raise ValueError("manifest mismatch")
        print(*report(data), sep="\n")
    elif sys.argv[1:2] == ["--rss"]:
        execute(fixture(sys.argv[2]), sys.argv[3])
        print(next(x.split()[1] for x in Path("/proc/self/status").read_text().splitlines()
                   if x.startswith("VmHWM:")))
    elif sys.argv[1:2] == ["--heap"]:
        print(memory(*sys.argv[2:]))
    elif not sys.argv[1:]:
        print(json.dumps(manifest()), flush=True)
        for name in NAMES:
            print(json.dumps(measure(name)), flush=True)
    else:
        raise SystemExit("use --check or no arguments")
