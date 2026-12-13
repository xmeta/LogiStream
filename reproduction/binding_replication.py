"""Preregistered replication of whole-argument order normalization (#115).

Run once on a clean checkout of the execution commit. Output is exclusive-create.
"""
import json
from math import ceil
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from time import perf_counter_ns

import numpy as np

from logistream.experiments.binding import Receipt, check, fit, predict
from reproduction.binding_repair import canonical, orders, swap
from reproduction.binding_replication_analysis import decision
from reproduction.binding_replication_panel import CELLS, SEEDS, pairs, panel

METHODS = ("rule", "direct", "position")


def ledger(split):
    records = {}
    for a, b in pairs(split):
        for x, y in ((a, b), (b, a)):
            for sign in range(2):
                records[x, y, sign] = len(records) + 1
    return records


def query(text, method, weights, order, live, version):
    fact = predict(canonical(text, order) if order is not None else text, method, weights)
    if fact not in live:
        return fact, None
    receipt = Receipt(text, version, fact, live[fact])
    return fact, receipt if check(live, version, text, receipt) else None


def measure(cell, method, seed, normalized, weights, order, queries, live, novel, groups):
    used = order if normalized else None
    correct = [0] * groups
    by_form = {}
    exact = wrong = abstain = stale = withdrawn = inconsistent = applied = 0
    times = []
    for form in sorted({row[1] for row in queries}):
        by_form[form] = [0] * groups
    for group, form, text, label in queries:
        if used is not None:
            applied += canonical(text, used) != text
        begin = perf_counter_ns()
        fact, receipt = query(text, method, weights, used, live, 1)
        times.append(perf_counter_ns() - begin)
        exact += fact == label
        other = swap(text)
        inconsistent += fact != predict(canonical(other, used) if used is not None else other,
                                        method, weights)
        revised = live.copy()
        del revised[label]
        if receipt is None:
            abstain += 1
        else:
            stale += check(revised, 2, text, receipt)
            if receipt == Receipt(text, 1, label, live[label]):
                correct[group] += 1
                by_form[form][group] += 1
            else:
                wrong += 1
        withdrawn += query(text, method, weights, used, revised, 2)[1] is not None
    return dict(cell=cell, method=method, seed=seed, normalized=normalized, novel=novel,
                n=len(times), per_pair=correct,
                per_form={str(k): v for k, v in by_form.items()}, correct=sum(correct), exact=exact,
                wrong=wrong, abstain=abstain, stale=stale, withdrawn=withdrawn,
                applied=applied, inconsistent=inconsistent, median_ns=median(times),
                p95_ns=sorted(times)[ceil(len(times) * .95) - 1])


def run_cell(cell, split):
    spec = CELLS[cell]
    train = list(panel("train", spec["train"]))
    order = orders(train)
    live = ledger(split)
    seen = [r for r in panel(split, spec["train"])]
    novel = [r for r in panel(split, spec["novel"])]
    rows = []
    for seed in SEEDS:
        for method in METHODS:
            begin = perf_counter_ns()
            weights = [] if method == "rule" else fit(train, method, seed)
            learning = perf_counter_ns() - begin
            for normalized in (False, True):
                for is_novel, queries in ((False, seen), (True, novel)):
                    row = measure(cell, method, seed, normalized, weights, order,
                                  queries, live, is_novel, len(pairs(split)))
                    row["train_ns"] = learning if weights else 0
                    rows.append(row)
        print(cell, seed, flush=True)
    return rows


def run():
    if subprocess.check_output(["git", "status", "--porcelain"]):
        raise ValueError("run from a clean checkout")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    rows = [row for cell in CELLS for row in run_cell(cell, "test")]
    result = dict(head=head, python=sys.version, numpy=np.__version__,
                  platform=platform.platform(), rows=rows)
    try:
        result.update(decision(rows))
    except Exception as error:  # noqa: BLE001 - never lose the one-shot rows
        # Keep the one-shot rows even if validation fails; the status says so.
        result.update(status="INVALID", error=f"{type(error).__name__}: {error}")
    return result


if __name__ == "__main__":
    path = Path(sys.argv[1])
    if path.exists():
        raise FileExistsError(path)
    result = run()
    with path.open("x", encoding="utf8", newline="\n") as out:
        json.dump(result, out, separators=(",", ":"))
        out.write("\n")
    if result["status"] == "INVALID":
        raise SystemExit(result["error"])
