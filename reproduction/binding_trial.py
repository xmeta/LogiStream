"""Run only on the frozen pair partitions. Output is exclusive-create."""
import json
from math import ceil
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from time import perf_counter_ns
import tracemalloc

import numpy as np

from logistream.experiments.binding import answer, check, fit
from reproduction.binding_analysis import decision
from reproduction.binding_panel import pairs, panel


def ledger(split):
    records = {}
    for a, b in pairs(split):
        for x, y in ((a, b), (b, a)):
            for sign in range(2):
                records[x, y, sign] = len(records) + 1
    return records


def measure(method, seed, train, queries, live, novel):
    begin = perf_counter_ns()
    weights = [] if method == "rule" else fit(train, method, seed)
    learning = perf_counter_ns() - begin if weights else 0
    times = []
    actor = sign = exact = abstain = wrong = stale = withdrawn = 0
    correct = [0] * (1 + max(row[0] for row in queries))
    for group, _, text, label in queries:
        begin = perf_counter_ns()
        candidate, receipt = answer(live, 1, text, method, weights)
        times.append(perf_counter_ns() - begin)
        actor += candidate[:2] != label[:2]
        sign += candidate[2] != label[2]
        exact += candidate == label
        if receipt is None:
            abstain += 1
        elif (receipt.fact, receipt.source, receipt.version, receipt.text) == (
                label, live[label], 1, text):
            correct[group] += 1
        else:
            wrong += 1
        # Each challenge is an isolated fork of the original dictionary.
        revised = live.copy()
        del revised[label]
        if receipt is not None:
            stale += check(revised, 2, text, receipt)
        withdrawn += answer(revised, 2, text, method, weights)[1] is not None
    peak = None
    if seed == 11511:
        tracemalloc.start()
        try:
            model = [] if method == "rule" else fit(train, method, seed)
            for _, _, text, _ in queries:
                answer(live, 1, text, method, model)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    return dict(method=method, seed=seed, novel=novel, n=len(times), per_pair=correct,
                correct=sum(correct), exact=exact, actor_errors=actor, polarity_errors=sign,
                abstain=abstain, wrong=wrong, stale=stale, withdrawn=withdrawn,
                train_ns=learning, median_ns=median(times),
                p95_ns=sorted(times)[ceil(len(times) * .95) - 1],
                weight_bytes=sum(w.nbytes for w in weights), peak=peak)


def run():
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if subprocess.check_output(["git", "status", "--porcelain"]):
        raise ValueError("run from a clean checkout")
    train, live = list(panel("train")), ledger("test")
    rows = []
    methods = ["rule", "direct", "position", "scramble"]
    for novel in (False, True):
        queries = [r for r in panel("test") if (r[1] == 3) == novel]
        for seed in range(11511, 11516):
            k = seed % len(methods)
            for method in methods[k:] + methods[:k]:
                rows.append(measure(method, seed, train, queries, live, novel))
            print(seed, novel, flush=True)
    return dict(head=head, python=sys.version, numpy=np.__version__, platform=platform.platform(),
                rows=rows, **decision(rows))


if __name__ == "__main__":
    path = Path(sys.argv[1])
    if path.exists():
        raise FileExistsError(path)
    result = run()
    with path.open("x", encoding="utf8", newline="\n") as out:
        json.dump(result, out, separators=(",", ":"))
        out.write("\n")
