"""Exploratory comparison on pinned release deltas and a hot-root control."""

import json
import platform
import sys
import tracemalloc
from statistics import median

from logistream.experiments.reachability_shortcuts import Gate
from reproduction.release_delta import FACTORIES, load, oracle, pato, replay, stream

ROUTES = {**FACTORIES, "gate": Gate}


def run(*args, **kwargs):
    return replay(*args, factories=ROUTES, **kwargs)


def benchmark(before, after, seed, bulk):
    initial, batches = stream(before, after, seed)
    changes = [(s, f) for s, f, _ in batches]
    if bulk:
        qs = [q for _, _, questions in batches for q in questions]
        batches = [(s, f, []) for s, f in changes]
        batches[-1] = (*changes[-1], qs)
    groups = [
        (changes if bulk else [(s, f)], qs, slots, labels)
        for (s, f, qs), (slots, labels) in zip(
            batches, oracle(initial, batches), strict=True
        )
        if qs
    ]
    routes = ["shared", "sparse", "gate"]
    runs = {r: [] for r in routes}
    tips = set()
    for j in range(3):
        k = (seed + j) % 3
        for r in routes[k:] + routes[:k]:
            elapsed, setup, tip, _ = run(r, initial, groups)
            tips.add(tip)
            runs[r].append([elapsed, setup])
    if len(tips) != 1:
        raise ValueError("ledger mismatch")
    positives = sum(a for *_, labels in groups for a, b in labels)
    if run("gate", initial, groups, attack=True)[3] != positives:
        raise ValueError("missing omission probe")
    m = Gate()
    for i, f in enumerate(initial):
        m.update(i, f)
    for updates, questions, *_ in groups:
        for s, f in updates:
            m.update(s, f)
        for q in questions:
            m.ask(*q)
    peaks = {}
    if seed == 811:
        for r in routes:
            tracemalloc.start()
            try:
                peaks[r] = run(r, initial, groups, heap=True)
            finally:
                tracemalloc.stop()
    return dict(
        seed=seed,
        bulk=bulk,
        questions=len(changes) * 32,
        positive=positives,
        empty=m.empty,
        direct=m.direct,
        builds=m.builds,
        runs_ns=runs,
        peak_bytes=peaks,
        median_ms={r: median(t for t, _ in runs[r]) / 1e6 for r in routes},
    )


def control():
    initial = [(False, x, x + 1) for x in range(64)]
    questions = [(0, 2 + i % 63) for i in range(32768)]
    updates = [(64, None, questions)]
    slots, labels = next(oracle(initial, updates))
    groups = [([(64, None)], questions, slots, labels)]
    times = {"gate": [], "sparse": []}
    for j in range(10):
        for r in list(times)[:: 1 if j % 2 else -1]:
            times[r].append(run(r, initial, groups)[0])
    return dict(times_ns=times, ratio=median(times["gate"]) / median(times["sparse"]))


if __name__ == "__main__":
    if sys.argv[1:] == ["--control"]:
        print(json.dumps(control()))
    elif sys.argv[1:]:
        raise SystemExit(
            "usage: python -m reproduction.reachability_shortcuts [--control]"
        )
    else:
        for name, loader in [("envo", load), ("pato", pato)]:
            before, after = list(loader())[-2:]
            for bulk in [False, True]:
                for seed in range(811, 817):
                    row = benchmark(before, after, seed, bulk)
                    print(
                        json.dumps(
                            dict(
                                graph=name,
                                python=sys.version,
                                platform=platform.platform(),
                                **row,
                            )
                        ),
                        flush=True,
                    )
