"""Summarize all paired cells from the exploratory reachability experiment."""
import json
from pathlib import Path
from statistics import median
import sys


def summarize(rows):
    cells = {(r["graph"], r["bulk"], r["seed"]): r for r in rows}
    expected = {(g, b, s) for g in ("envo", "pato") for b in (False, True)
                for s in range(811, 817)}
    if set(cells) != expected or len(rows) != len(expected):
        raise ValueError("missing, unexpected or duplicate trial")
    for graph in ("envo", "pato"):
        for bulk in (False, True):
            group = [cells[graph, bulk, seed] for seed in range(811, 817)]
            times = []
            for row in group:
                runs = row["runs_ns"]
                if any(len(runs[r]) != 3 for r in ("shared", "sparse", "gate")):
                    raise ValueError("expected three timing repetitions")
                times.append({r: median(t for t, _ in trials) / 1e6
                              for r, trials in runs.items()})
            ratios = [t["gate"] / t["sparse"] for t in times]
            peaks = group[0]["peak_bytes"]
            questions = sum(r["questions"] for r in group)
            shortcuts = sum(r["empty"] + r["direct"] for r in group)
            yield dict(graph=graph, bulk=bulk, questions=questions,
                       positive=sum(r["positive"] for r in group),
                       shortcuts=shortcuts, shortcut_percent=100 * shortcuts / questions,
                       median_ms={k: median(t[k] for t in times) for k in times[0]},
                       paired_ratio=median(ratios), wins=sum(a < 1 for a in ratios),
                       peak_ratio=peaks["gate"] / peaks["sparse"])


if __name__ == "__main__":
    path = Path(sys.argv[1])
    for result in summarize([json.loads(s) for s in path.read_text(encoding="utf-8").splitlines()]):
        print(json.dumps(result))
