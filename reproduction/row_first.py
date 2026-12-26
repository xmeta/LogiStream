"""Compare equal FIFO budgets on release deltas and an indirect-only chain."""
import json
import platform
import sys
import tracemalloc
from statistics import median

from logistream.experiments.reachability_shortcuts import Gate, RowFirst
from logistream.experiments.versioned_rows import SparseSupports
from reproduction.release_delta import load, oracle, pato, replay, stream

ROUTES = {"sparse": SparseSupports, "gate": Gate, "row": RowFirst}


def trial(initial, batches, interval, seed, repeats=3, heap=False):
    groups, changes = [], []
    items = []
    pending = []
    for i, (s, fact, qs) in enumerate(batches, 1):
        pending.extend(qs)
        emit = i == len(batches) or (interval and i % interval == 0)
        items.append((s, fact, pending if emit else []))
        if emit:
            pending = []
    for (s, fact, qs), (slots, labels) in zip(items, oracle(initial, items), strict=True):
        changes.append((s, fact))
        if qs:
            groups.append((changes, qs, slots, labels))
            changes = []

    times = {k: [] for k in ROUTES}
    tips = set()
    order = list(ROUTES)
    for rep in range(repeats):
        offset = (seed + rep) % len(order)
        for k in order[offset:] + order[:offset]:
            elapsed, _, tip, _ = replay(k, initial, groups, factories=ROUTES)
            times[k].append(elapsed)
            tips.add(tip)
    positives = sum(p for *_, labels in groups for p, _ in labels)
    if len(tips) != 1 or replay("row", initial, groups, attack=True,
                                factories=ROUTES)[3] != positives:
        raise ValueError("ledger or omission mismatch")
    peaks = {}
    if heap:
        for k in ROUTES:
            tracemalloc.start()
            try:
                peaks[k] = replay(k, initial, groups, heap=True, factories=ROUTES)
            finally:
                tracemalloc.stop()
    return dict(seed=seed, interval=interval, questions=sum(len(q) for _, q, *_ in groups),
                positives=positives, times_ns=times, peak_bytes=peaks,
                ratios={k: median(t) / median(times["sparse"]) for k, t in times.items()})


def main():
    def emit(name, row):
        print(json.dumps(dict(graph=name, python=sys.version.split()[0],
                              system=platform.system(), **row)), flush=True)

    chain = [(False, x, x+1) for x in range(64)]
    queries = [(0, 2+i%63) for i in range(32768)]
    emit("chain", trial(chain, [(64, None, queries)], 1, 0, repeats=21))
    for name, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for interval in (1, 16, 0):
            for seed in range(811, 817):
                emit(name, trial(*stream(before, after, seed), interval, seed, heap=seed == 811))


if __name__ == "__main__":
    main()
