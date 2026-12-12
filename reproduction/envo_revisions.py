"""External release replay. See docs/envo-revisions.md for the frozen protocol."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import platform
from random import Random
from statistics import median
import sys
from time import perf_counter_ns as clock
import tracemalloc

from logistream.experiments.indexed_memory import IndexedMemory
from logistream.experiments.point_reachability import PointMemory
from logistream.experiments.reusable_cuts import CutMemory
from logistream.experiments.revision_forest import Memory
from reproduction.envo_source import load, SOURCES
from reproduction.revision_forest import score

ROUTES = ("early", "both", "portal", "flush", "indexed")


def closure(edges):
    # Fixed point by relation composition. No reflexive initialization.
    out = defaultdict(set)
    for x, y in edges:
        out[x].add(y)
    result = set(edges)
    frontier = result.copy()
    while frontier:
        frontier = {(x, z) for x, y in frontier for z in out[y]} - result
        result.update(frontier)
    return result


def collisions(nodes, edges, truth):
    aliases = defaultdict(list)
    key = {x: int(str(x)[1:]) for x in nodes}
    for x in nodes:
        aliases[key[x]].append(x)
    merged = closure({(key[x], key[y]) for x, y in edges})
    lifted = {(x, y) for a, b in merged for x in aliases[a] for y in aliases[b]}
    if not truth <= lifted:
        raise ValueError("projection lost a path")
    return dict(collisions=sum(len(v) > 1 for v in aliases.values()),
                spurious=len(lifted - truth), denominator=len(nodes)**2)


def panel(graphs):
    rows, stages = [], []
    active, old, truth, slots = {}, set(), set(), {}
    number = 0
    for i, (nodes, edges) in enumerate(graphs):
        removed, added = old - edges, edges - old
        changes = []
        for edge in sorted(removed):
            slot, n = slots.pop(edge)
            del active[n]
            changes.append((slot, None))
            number += 1
        for edge in sorted(added):
            number += 1
            fact = (False, *edge)
            slots[edge] = number, number
            active[number] = fact
            changes.append((number, fact))
        current = closure(edges)
        queries = []
        if i:
            rng = Random(610 + i - 1)
            queries = sorted(truth | {(y, x) for x, y in truth})
            previous = graphs[i - 1][0]
            queries += [(rng.choice(previous), rng.choice(previous)) for _ in range(len(queries))]
            rng.shuffle(queries)
        rows.append(dict(nodes=len(nodes), edges=len(edges), added=len(added), removed=len(removed),
                         reachable=len(current), lost=len(truth - current), gained=len(current - truth),
                         questions=len(queries), positives=sum(q in current for q in queries),
                         **collisions(nodes, edges, current)))
        stages.append((changes, queries, current, active.copy()))
        old, truth = edges, current
    return stages, rows


def engine(route):
    if route == "indexed":
        return IndexedMemory()
    if route == "flush":
        return Memory(route)
    if route == "portal":
        return CutMemory(route)
    return PointMemory(route)


def attacks(stages):
    # Prepare probes on a separate writer, without warming any timed route.
    m = Memory("flush")
    probes = [[]]
    for changes, _, truth, _ in stages[:-1]:
        for slot, fact in changes:
            m.update(slot, fact)
        probes.append([m.ask(*q) for q in sorted(truth)[:100]])
    return probes


def replay(route, stages, probes, heap=False):
    times, tips, rejected = [], [], 0
    start = clock()
    m = engine(route)
    for i, (changes, queries, truth, records) in enumerate(stages):
        if i:
            start = clock()
        for slot, fact in changes:
            m.update(slot, fact)
        update = clock() - start
        tips.append(m.tip.hex())
        elapsed = 0
        for j in range(0, len(queries), 256):
            batch = queries[j:j + 256]
            start = clock()
            answers = []
            for q in batch:
                a = m.ask(*q)
                if not m.check_evidence(a, q):
                    raise ValueError("invalid evidence")
                answers.append(a)
            elapsed += clock() - start
            if not heap:
                for q, a in zip(batch, answers, strict=True):
                    score(records, q, a, (q in truth, False))
        if not heap and changes:
            for a in probes[i]:
                if m.check_evidence(a, a.query):
                    raise ValueError("accepted old evidence")
                rejected += 1
        times.append([update, elapsed])
    if heap:
        return tracemalloc.get_traced_memory()[1]
    return dict(ns=sum(sum(pair) for pair in times), stages=times, tips=tips, rejected=rejected,
                splits=getattr(m, "splits", 0), hits=getattr(m, "hits", 0))


def study():
    stages, rows = panel(list(load()))
    probes = attacks(stages)
    runs = {r: [] for r in ROUTES}
    peaks = {}
    for k in range(5):
        for r in ROUTES[k:] + ROUTES[:k]:
            trial = replay(r, stages, probes)
            if runs["early"] and trial["tips"] != runs["early"][0]["tips"]:
                raise ValueError("history mismatch")
            runs[r].append(trial)
        print("round", k + 1, flush=True)
    for r in ROUTES:
        tracemalloc.start()
        try:
            peaks[r] = replay(r, stages, probes, heap=True)
        finally:
            tracemalloc.stop()
    return dict(sources=SOURCES, python=sys.version, platform=platform.platform(),
                rows=rows, runs=runs, peaks=peaks)


def summary(data):
    for row in data["rows"]:
        print(row)
    runs, peaks = data["runs"], data["peaks"]
    for r in ROUTES:
        print(r, round(median(t["ns"] for t in runs[r]) / 1e6, 2), round(peaks[r] / 2**20, 2),
              runs[r][0]["rejected"], runs[r][0]["hits"], runs[r][0]["splits"])
    for k in range(5):
        a, b, p, f, x = (runs[r][k]["ns"] for r in ROUTES)
        print(k, round(p / b, 4), round(x / min(a, b, p, f), 4))
    print("peak ratio", peaks["indexed"] / peaks["flush"])


if __name__ == "__main__":
    if sys.argv[1] == "summary":
        summary(json.loads(Path(sys.argv[2]).read_bytes()))
    else:
        out = Path(sys.argv[1])
        out.parent.mkdir(exist_ok=True, parents=True)
        if out.exists():
            raise FileExistsError(out)
        data = study()
        with out.open("x", encoding="utf8", newline="\n") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        summary(data)