"""Paired synthetic revisions on two real graph projections. See docs/versioned-rows.md."""
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import product
import json
from pathlib import Path
import platform
from random import Random
from statistics import median
import sys
from time import perf_counter_ns as clock
import tracemalloc

from logistream.experiments.checked_rows import SharedMemory
from logistream.experiments.versioned_rows import VersionedMemory
from reproduction.checked_rows import PATO, pato
from reproduction.envo_source import SOURCES, load
from reproduction.revision_forest import score

ROUTES = ("shared", "flush", "fifo", "select")
MODES = ("uniform", "hot", "mixed")


def stream(nodes, edges, seed, mode):
    update, roots, ends, pool = (Random(seed + i * 10000) for i in range(4))
    hot = pool.sample(nodes, 32)
    initial = [(False, x, y) for x, y in sorted(edges)]
    parents = defaultdict(list)
    for _, x, y in initial:
        parents[x].append(y)
    batches = []
    for j in range(128):
        slot = update.randrange(len(initial))
        _, x, y = initial[slot]
        kind = update.randrange(4)
        if kind == 3:
            y = update.choice(nodes)
        fact = None if not kind else (kind == 1, x, y)
        queries = [(x, y)]
        choices = hot if mode == "hot" or (mode == "mixed" and j // 16 % 2) else nodes
        for _ in range(31):
            root = roots.choice(choices)
            candidates = parents.get(root) if ends.randrange(2) else None
            queries.append((root, ends.choice(candidates or nodes)))
        batches.append((slot, fact, queries))
    return initial, batches


def oracle(initial, batches):
    slots = dict(enumerate(initial, 1))
    ids = dict(enumerate(slots))
    for i, (slot, fact, queries) in enumerate(batches, len(initial) + 1):
        slots.pop(ids.get(slot), None)
        if fact is not None:
            slots[i] = fact
        ids[slot] = i
        out, objections = defaultdict(list), set()
        for negative, x, y in slots.values():
            if negative:
                objections.add((x, y))
            else:
                out[x].append(y)
        labels = []
        for x, y in queries:
            todo, seen = list(out[x]), set()
            while todo:
                v = todo.pop()
                if v not in seen:
                    seen.add(v)
                    todo.extend(out[v])
            labels.append((y in seen, (x, y) in objections))
        yield slots.copy(), labels


def replay(route, initial, batches, truth=None, attack=False):
    times, previous = [], None
    start = clock()
    m = SharedMemory() if route == "shared" else VersionedMemory(route)
    for slot, fact in enumerate(initial):
        m.update(slot, fact)
    setup = clock() - start
    for j, (slot, fact, queries) in enumerate(batches):
        start = clock()
        m.update(slot, fact)
        answers = [m.ask(*q) for q in queries]
        elapsed = clock() - start
        if truth is not None:
            times.append(elapsed)
            active, labels = truth[j]
            for q, a, label in zip(queries, answers, labels, strict=True):
                if a.tip != m.tip or a.query != q:
                    raise ValueError("wrong binding")
                score(active, q, a, label)
                if attack:
                    if not m.check_evidence(a, q):
                        raise ValueError("valid answer rejected")
                    if a.path and m.check_evidence(replace(a, path=()), q):
                        raise ValueError("accepted omitted path")
                    if a.objection is not None and m.check_evidence(replace(a, objection=None), q):
                        raise ValueError("accepted omitted objection")
            if attack and previous and m.check_evidence(previous, previous.query):
                raise ValueError("accepted stale answer")
            previous = answers[0]
    if truth is None:
        return tracemalloc.get_traced_memory()[1]
    return [setup + sum(times), setup, sorted(times)[121], m.tip.hex(),
            len(m.trees), getattr(m, "reused", 0)]


def trial(graph, nodes, edges, seed, mode):
    initial, batches = stream(nodes, edges, seed, mode)
    truth = list(oracle(initial, batches))
    counts = Counter(f"{int(p)}{int(n)}" for _, pairs in truth for p, n in pairs)
    runs, peaks = {r: [] for r in ROUTES}, {}
    for rep in range(4):
        k = (seed + rep) % 4
        for r in ROUTES[k:] + ROUTES[:k]:
            runs[r].append(replay(r, initial, batches, truth))
    for r in ROUTES:
        replay(r, initial, batches, truth, attack=True)
        if seed == 711:
            tracemalloc.start()
            try:
                peaks[r] = replay(r, initial, batches)
            finally:
                tracemalloc.stop()
    print(graph, mode, seed, flush=True)
    return dict(graph=graph, mode=mode, seed=seed, counts=counts, runs=runs, peaks=peaks)


def study():
    rows = []
    for name, loader in (("envo", load), ("pato", pato)):
        nodes, edges = list(loader())[-1]
        for mode, seed in product(MODES, range(711, 717)):
            rows.append(trial(name, nodes, edges, seed, mode))
    return dict(python=sys.version, platform=platform.platform(), sources=[SOURCES[-1], PATO[-1]], rows=rows)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.parent.mkdir(exist_ok=True, parents=True)
    if out.exists():
        raise FileExistsError(out)
    data = study()
    with out.open("x", encoding="utf8", newline="\n") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
