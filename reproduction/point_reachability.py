"""Paired point-query study. See docs/point-reachability.md."""
from collections import Counter
from itertools import product
import json
import platform
from random import Random
from statistics import median
import sys
from time import perf_counter_ns as clock
import tracemalloc

from logistream.experiments.point_reachability import PointMemory
from logistream.experiments.revision_forest import Memory
from reproduction.revision_forest import score

ROUTES = ("flush", "retain", "early", "both")
FOLLOWUP = ("retain", "both", "filtered")


def stream(seed, split, fixed, n=4096):
    rng, roots, ends = (Random(seed + k) for k in (0, 10000, 20000))
    width = n // 2 if split else n

    def edge(x):
        return False, x, x // width * width + rng.randrange(width)

    initial = [edge(x) for x in range(n) for _ in range(3)]
    batches = []
    for _ in range(64):
        slot, kind = rng.randrange(len(initial)), rng.randrange(8)
        x = slot // 3
        fact = None if not kind else (True, x, rng.randrange(n)) if kind == 1 else edge(x)
        queries = [(0 if fixed else roots.randrange(n), ends.randrange(n)) for _ in range(8)]
        batches.append((slot, fact, queries))
    return initial, batches


def oracle(initial, batches):
    active = initial.copy()
    labels = []
    for slot, fact, queries in batches:
        active[slot] = fact
        rev = [[] for _ in range(len(initial) // 3)]
        deny = set()
        for item in active:
            if item is not None:
                neg, x, y = item
                if neg:
                    deny.add((x, y))
                else:
                    rev[y].append(x)
        answers = []
        for x, y in queries:
            stack, seen = rev[y].copy(), set()
            while stack:
                v = stack.pop()
                if v == x:
                    break
                if v not in seen:
                    seen.add(v)
                    stack.extend(rev[v])
            else:
                answers.append((False, (x, y) in deny))
                continue
            answers.append((True, (x, y) in deny))
        labels.append(answers)
    return labels


def run(route, initial, batches, labels=None, *, factory=None, stats=None):
    times, previous = [], None
    if labels is not None:
        records = dict(enumerate(initial, 1))
        ids = list(records)
    start = clock()
    if factory is None:
        factory = Memory if route in ("flush", "retain") else PointMemory
    m = factory(route)
    for slot, fact in enumerate(initial):
        m.update(slot, fact)
    setup = clock() - start
    for j, (slot, fact, queries) in enumerate(batches):
        start = clock()
        m.update(slot, fact)
        answers = []
        for q in queries:
            a = m.ask(*q)
            if not m.check_evidence(a, q):
                raise ValueError("bad witness")
            answers.append(a)
        elapsed = clock() - start
        if labels is not None:
            times.append(elapsed)
            records.pop(ids[slot], None)
            ids[slot] = len(initial) + j + 1
            if fact is not None:
                records[ids[slot]] = fact
            for q, a, label in zip(queries, answers, labels[j], strict=True):
                score(records, q, a, label)
            if previous and m.check_evidence(previous, previous.query):
                raise ValueError("accepted old evidence")
            previous = answers[0]
    if labels is None:
        return tracemalloc.get_traced_memory()[1]
    if stats is not None:
        stats.append((m.hits, m.restored_hits, m.splits))
    return [setup + sum(times), setup, sorted(times)[(95 * len(times) - 1) // 100]]


def study(routes=ROUTES, first=211):
    rows = []
    for split, fixed, seed in product((False, True), (False, True), range(first, first + 6)):
        initial, batches = stream(seed, split, fixed)
        labels = oracle(initial, batches)
        runs = {r: [] for r in routes}
        for rep in range(3):
            k = (seed + rep) % len(routes)
            for r in routes[k:] + routes[:k]:
                runs[r].append(run(r, initial, batches, labels))
        counts = Counter(f"{int(p)}{int(n)}" for batch in labels for p, n in batch)
        rows.append(dict(split=split, fixed=fixed, seed=seed, runs=runs, counts=counts))
        print(split, fixed, seed, flush=True)
    for row in rows:
        if row["seed"] == first:
            initial, batches = stream(first, row["split"], row["fixed"])
            row["peak"] = {}
            for r in routes:
                tracemalloc.start()
                try:
                    row["peak"][r] = run(r, initial, batches)
                finally:
                    tracemalloc.stop()
    return dict(python=sys.version, platform=platform.platform(), rows=rows)


def summary(rows):
    first = rows[0]["seed"]
    if first not in (211, 311) or len(rows) != 24:
        raise ValueError("unexpected panel")
    routes = FOLLOWUP if first == 311 else ROUTES
    for split, fixed in product((False, True), repeat=2):
        group = [r for r in rows if (r["split"], r["fixed"]) == (split, fixed)]
        if [r["seed"] for r in group] != list(range(first, first + 6)):
            raise ValueError("panel")
        totals = Counter()
        ratios = []
        times = []
        for row in group:
            totals.update(row["counts"])
            if (set(row["runs"]) != set(routes) or sum(row["counts"].values()) != 512
                    or any(len(v) != 3 for v in row["runs"].values())):
                raise ValueError("incomplete")
            values = [[median(t[i] for t in row["runs"][r]) / 1e6 for r in routes]
                      for i in range(3)]
            times.append(values)
            baseline = values[0][1] if first == 311 else min(values[0][:-1])
            ratios.append(values[0][-1] / baseline)
        threshold = 1.25 if first == 311 and not split else .5
        print(split, fixed, totals, "wins", sum(v <= threshold for v in ratios),
              "ratios", [round(v, 3) for v in ratios])
        for i, metric in enumerate(("total", "setup", "p95")):
            print(metric, [round(median(t[i][j] for t in times), 2) for j in range(len(routes))])
        print("MiB", [round(group[0]["peak"][r] / 2**20, 2) for r in routes])


if __name__ == "__main__":
    if sys.argv[1] == "summary":
        with open(sys.argv[2], encoding="utf8") as f:
            summary(json.load(f)["rows"])
    else:
        data = study(FOLLOWUP, 311) if "--filter" in sys.argv else study()
        with open(sys.argv[1], "x", encoding="utf8", newline="\n") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        summary(data["rows"])
