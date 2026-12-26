"""Check counts and aggregate the two development runs of suffix sharing."""
import json
from statistics import median
import sys


def checked(rows):
    cells = {}
    for row in rows:
        key = row["graph"], row["kind"], row["budget"], row["seed"]
        if key in cells:
            raise ValueError("duplicate cell")
        modes = row["times_ns"]
        chosen = "fused" if "fused" in modes else "share"
        if any(len(ts) != 6 for ts in modes.values()):
            raise ValueError("missing repetition")
        for k, ratio in row["ratios"].items():
            if ratio != median(modes[chosen]) / median(modes[k]):
                raise ValueError("ratio mismatch")
        if any(stats["peak"] > row["budget"] for stats in row["stats"].values()):
            raise ValueError("excess payload")
        if chosen == "fused" and row["stats"]["fused"] != row["stats"]["share"]:
            raise ValueError("unexpected change in cache behavior")
        cells[key] = row
    if len(cells) != 56:
        raise ValueError("expected 56 cells")
    return cells


def summarize(cells):
    for graph in ("chain", "envo", "pato"):
        kinds = ("stable", "prefix", "cut", "separate") if graph == "chain" else (
            "fixed", "moving", "mixed")
        seeds = [891] if graph == "chain" else range(891, 895)
        for kind in kinds:
            for budget in (8192, 131072 if graph == "chain" else 32768):
                group = [cells[graph, kind, budget, s] for s in seeds]
                ratios = {k: round(median(r["ratios"][k] for r in group), 3)
                          for k in group[0]["ratios"]}
                builds = {k: sum(r["stats"][k]["builds"] for r in group)
                          for k in group[0]["stats"]}
                yield graph, kind, budget, ratios, builds


if __name__ == "__main__":
    for result in summarize(checked(map(json.loads, sys.stdin))):
        print(json.dumps(result))
