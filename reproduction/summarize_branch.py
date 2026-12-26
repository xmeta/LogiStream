"""Check paired timing records for either binary-fork comparison."""
import json
from statistics import median
import sys


def summarize(rows):
    cells = {}
    mode = "repeat" if "repeat" in rows[0]["times_ns"] else "split"
    controls = ["single", "split" if mode == "repeat" else "direct"]
    for r in rows:
        key = r["graph"], r["kind"], r["budget"], r["seed"]
        if key in cells:
            raise ValueError("duplicate cell")
        times = r["times_ns"]
        for k in controls + [mode]:
            if len(times[k]) != 6 or r["counts"][k][1] > r["budget"]:
                raise ValueError("repetition or budget mismatch")
        for k in controls:
            if median(times[mode])/median(times[k]) != r["ratios"][k]:
                raise ValueError("incorrect paired ratio")
        cells[key] = r
    if len(cells) != 38:
        raise ValueError("expected 38 cells")
    for graph in ("fork", "envo", "pato"):
        kinds = ("stable", "fallback", "both") if graph == "fork" else ("fixed", "mixed")
        budgets = (1024, 8192) if graph == "fork" else (8192, 32768)
        seeds = [901] if graph == "fork" else range(901, 905)
        for kind in kinds:
            for budget in budgets:
                group = [cells[graph, kind, budget, s] for s in seeds]
                yield dict(graph=graph, kind=kind, budget=budget, mode=mode,
                           ratios={k: median(r["ratios"][k] for r in group) for k in controls},
                           faster={k: sum(r["ratios"][k] < 1 for r in group) for k in controls},
                           builds={k: sum(r["counts"][k][0] for r in group)
                                   for k in controls + [mode]},
                           splits=sum(r["counts"][mode][2] for r in group))


if __name__ == "__main__":
    for result in summarize([json.loads(line) for line in sys.stdin]):
        print(json.dumps(result))
