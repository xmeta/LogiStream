"""Confirm incremental index costs on the final pair of releases in each series."""
from dataclasses import replace
import json
from pathlib import Path
import platform
from random import Random
import sys
from time import perf_counter_ns as clock
import tracemalloc

from logistream.experiments.checked_rows import SharedMemory
from logistream.experiments.versioned_rows import SparseSupports, VersionedMemory
from reproduction.checked_rows import PATO, pato
from reproduction.envo_source import SOURCES, load
from reproduction.revision_forest import score
from reproduction.versioned_rows import oracle

FACTORIES = {"shared": SharedMemory, "flush": lambda: VersionedMemory("flush"),
             "sparse": SparseSupports}


def stream(before, after, seed):
    old_nodes, old = before
    new_nodes, new = after
    nodes = sorted(set(old_nodes) | set(new_nodes))
    rng = Random(seed)
    initial = [(False, x, y) for x, y in sorted(old)]
    slots = {fact[1:]: i for i, fact in enumerate(initial)}
    batches = []
    for x, y in sorted(old - new) + sorted(new - old):
        slot = slots.setdefault((x, y), len(slots))
        fact = (False, x, y) if (x, y) in new else None
        queries = [(x, y)] + [(rng.choice(nodes), rng.choice(nodes)) for _ in range(31)]
        batches.append((slot, fact, queries))
    return initial, batches


def replay(route, initial, groups, heap=False, attack=False, *, factories=FACTORIES):
    elapsed = rejected = 0
    start = clock()
    m = factories[route]()
    for slot, fact in enumerate(initial):
        m.update(slot, fact)
    setup = clock() - start
    previous = m.ask(*groups[0][1][0]) if attack else None
    for changes, queries, active, labels in groups:
        start = clock()
        for slot, fact in changes:
            m.update(slot, fact)
        answers = [m.ask(*q) for q in queries]
        elapsed += clock() - start
        if heap:
            continue
        for q, a, label in zip(queries, answers, labels, strict=True):
            if a.query != q or a.tip != m.tip:
                raise ValueError("wrong binding")
            score(active, q, a, label)
            if attack:
                if not m.check_evidence(a, q):
                    raise ValueError("valid evidence rejected")
                if a.path:
                    if m.check_evidence(replace(a, path=()), q):
                        raise ValueError("accepted omission")
                    rejected += 1
        if attack and previous and m.check_evidence(previous, previous.query):
            raise ValueError("accepted stale answer")
        previous = answers[0]
    if heap:
        return tracemalloc.get_traced_memory()[1]
    return [setup + elapsed, setup, m.tip.hex(), rejected]


def trial(graph, before, after, seed, bulk):
    initial, batches = stream(before, after, seed)
    changes = [(slot, fact) for slot, fact, _ in batches]
    groups = []
    if bulk:
        queries = [q for _, _, qs in batches for q in qs]
        queries_by_step = [[] for _ in batches]
        queries_by_step[-1] = queries
    else:
        queries_by_step = [qs for _, _, qs in batches]
    items = [(s, f, q) for (s, f), q in zip(changes, queries_by_step, strict=True)]
    for (s, f, q), (active, labels) in zip(items, oracle(initial, items), strict=True):
        if q:
            groups.append((changes if bulk else [(s, f)], q, active, labels))
    timings = {r: [] for r in FACTORIES}
    routes = tuple(FACTORIES)
    for rep in range(3):
        k = (seed + rep) % 3
        for route in routes[k:] + routes[:k]:
            timings[route].append(replay(route, initial, groups)[:3])
    if len({run[2] for runs in timings.values() for run in runs}) != 1:
        raise ValueError("inconsistent ledger")
    peaks, rejected = {}, {}
    for route in routes:
        rejected[route] = replay(route, initial, groups, attack=True)[3]
        if seed == 811:
            tracemalloc.start()
            try:
                peaks[route] = replay(route, initial, groups, heap=True)
            finally:
                tracemalloc.stop()
    positives = sum(p for _, _, _, labels in groups for p, _ in labels)
    if set(rejected.values()) != {positives}:
        raise ValueError("missed probe")
    print(graph, seed, bulk, flush=True)
    return dict(graph=graph, seed=seed, bulk=bulk, changes=len(changes), positive=positives,
                rejected=rejected, runs=timings, peaks=peaks)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.parent.mkdir(exist_ok=True, parents=True)
    if out.exists():
        raise FileExistsError(out)
    rows = []
    for name, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for bulk in (False, True):
            for seed in range(811, 817):
                rows.append(trial(name, before, after, seed, bulk))
    with out.open("x", encoding="utf8", newline="\n") as f:
        json.dump(dict(python=sys.version, platform=platform.platform(),
                       sources=[SOURCES[-2:], PATO[-2:]], rows=rows), f, indent=2)
        f.write("\n")
