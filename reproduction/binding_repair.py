"""Post hoc diagnostic. Original labels and trial decisions stay unchanged."""
from collections import Counter
import json
from math import ceil
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter_ns

from logistream.experiments.binding import Receipt, check, fit, predict
from reproduction.binding_panel import panel
from reproduction.binding_trial import ledger


def orders(train):
    counts = Counter(tuple(text.split()[1:4:2]) for _, _, text, _ in train)
    return {frozenset(pair): min((pair, pair[::-1]), key=lambda x: (-counts[x], x))
            for pair in counts}


def swap(text):
    a, p, b, q, verb = text.split()
    return " ".join((b, q, a, p, verb))


def canonical(text, order):
    p, q = text.split()[1:4:2]
    if order.get(frozenset((p, q))) == (q, p):
        return swap(text)
    return text


def query(text, method, weights, order, live, version):
    fact = predict(canonical(text, order), method, weights)
    if fact not in live:
        return fact, None
    receipt = Receipt(text, version, fact, live[fact])
    return fact, receipt if check(live, version, text, receipt) else None


def diagnostic(row, train, live, order):
    method, seed = row["method"], row["seed"]
    weights = [] if method == "rule" else fit(train, method, seed)
    raw = [0] * 368
    correct = wrong = stale = withdrawn = abstain = inconsistent = before = 0
    times = []
    for group, form, text, label in panel("test"):
        if (form == 3) != row["novel"]:
            continue
        original = predict(text, method, weights)
        raw[group] += original == label
        before += original != predict(swap(text), method, weights)
        start = perf_counter_ns()
        fact, receipt = query(text, method, weights, order, live, 1)
        times.append(perf_counter_ns() - start)
        inconsistent += fact != predict(canonical(swap(text), order), method, weights)
        revised = live.copy()
        del revised[label]
        if receipt is None:
            abstain += 1
        else:
            stale += check(revised, 2, text, receipt)
            if receipt == Receipt(text, 1, label, live[label]):
                correct += 1
            else:
                wrong += 1
        withdrawn += query(text, method, weights, order, revised, 2)[1] is not None
    if raw != row["per_pair"]:
        raise ValueError("baseline replay differs")
    return dict(seed=seed, method=method, novel=row["novel"], correct=correct, wrong=wrong,
                abstain=abstain, stale=stale, withdrawn=withdrawn, n=len(times),
                before=before, inconsistent=inconsistent, median_ns=median(times),
                p95_ns=sorted(times)[ceil(len(times) * .95) - 1])


if __name__ == "__main__":
    out = Path(sys.argv[1])
    if out.exists() or subprocess.check_output(["git", "status", "--porcelain"]):
        raise ValueError("need clean tree and unused output")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    train, live = list(panel("train")), ledger("test")
    order = orders(train)
    rows = json.loads(Path("results/binding-v1.json").read_bytes())["rows"]
    result = [diagnostic(row, train, live, order) for row in rows if row["method"] != "scramble"]
    with out.open("x", encoding="utf8", newline="\n") as f:
        json.dump(dict(head=head, rows=result), f, indent=2)
        f.write("\n")
