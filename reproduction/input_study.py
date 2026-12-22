"""Fixed-format comparison. Public development inputs only."""
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import platform
import random
from statistics import median
import sys
from time import perf_counter_ns

from logistream.core.frontends import propose
from logistream.core.semantic_core import Snapshot, derive, verify
from reproduction.input_panel import NAMES, panel
from reproduction.learning_pilot import git

PERSONS = frozenset(NAMES)
RULES = tuple((("likes", a, b), (("prami", a, b),)) for a, b in product(NAMES, repeat=2))


def evaluate(candidate, expected):
    """Test-only explicit admission. Expected data selects queries, never facts."""
    snap = Snapshot(1, frozenset([candidate]), RULES)
    nodes, index = derive(snap)
    _, x, y = expected
    shifted = NAMES[(NAMES.index(y) + 1) % len(NAMES)]
    statuses = []
    for query in (("likes", x, y), ("likes", y, x), ("likes", x, shifted)):
        if query not in index:
            statuses.append("NONDERIVED")
        elif verify(snap, snap.identity, query, nodes[:index[query]+1]):
            statuses.append("VERIFIED")
        else:
            statuses.append("UNKNOWN")
    return statuses


def run_panel():
    inputs = [(kind, text.encode(), expected) for kind, text, expected in panel()]
    rows = []
    for kind, raw, expected in inputs:
        rows.append(dict(kind=kind, raw=raw.decode(), expected=expected, ns=[]))
    order = list(range(len(rows)))
    rng = random.Random(4801)
    for rep in range(11):
        rng.shuffle(order)
        for i in order:
            kind, raw, expected = inputs[i]
            start = perf_counter_ns()
            try:
                actual = propose(kind, raw, PERSONS)
            except ValueError:
                actual = None
            elapsed = perf_counter_ns() - start
            if rep == 0:
                rows[i].update(actual=actual, answers=evaluate(actual, expected)
                               if actual is not None and expected is not None else [])
            else:
                if rows[i]["actual"] != actual:
                    raise ValueError("unstable parser")
                rows[i]["ns"].append(elapsed)
    return rows


def summary(rows):
    result = {}
    for (kind, text, expected), row in zip(panel(), rows, strict=True):
        if (row["kind"] != kind or row["raw"] != text or
                row["expected"] != (list(expected) if expected else None) or
                len(row["ns"]) != 10 or any(type(t) is not int or t < 0 for t in row["ns"])):
            raise ValueError("invalid panel")
        cell = result.setdefault(kind, dict(total=0, supported=0, exact_ir=0, wrong_accept=0,
                                            abstain=0, correct=0, queries_correct=0, sizes=[], times=[]))
        cell["total"] += 1
        actual = row["actual"]
        if actual is None and row.get("answers") != []:
            raise ValueError("unexpected proof statuses for unevaluated input")
        cell["abstain"] += int(actual is None)
        cell["wrong_accept"] += int(actual is not None and actual != row["expected"])
        if expected is None:
            cell["correct"] += int(actual is None)
            continue
        cell["supported"] += 1
        cell["sizes"].append(len(text.encode()))
        cell["times"].append(median(row["ns"]))
        cell["exact_ir"] += int(actual == list(expected))
        targets = ["VERIFIED", "VERIFIED" if expected[1] == expected[2] else "NONDERIVED", "NONDERIVED"]
        if actual is not None:
            matches = 0
            for answer, target in zip(row["answers"], targets, strict=True):
                if answer not in ("VERIFIED", "NONDERIVED", "UNKNOWN"):
                    raise ValueError("invalid proof status for evaluated input")
                matches += int(answer == target)
            cell["queries_correct"] += matches
            cell["correct"] += int(matches == 3 and actual == list(expected))
    for cell in result.values():
        times = sorted(cell.pop("times"))
        sizes = cell.pop("sizes")
        cell.update(median_ns=median(times), p95_ns=times[60], mean_bytes=sum(sizes)/len(sizes))
    return result


def run(path):
    if git("status", "--porcelain"):
        raise ValueError("clean checkout required")
    rows = json.loads(json.dumps(run_panel()))
    report = summary(rows)
    data = dict(head=git("rev-parse", "HEAD"), python=sys.version, cpu=platform.processor(),
                panel=sha256(Path("reproduction/input_panel.py").read_bytes()).hexdigest(),
                rows=rows, summary=report)
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
