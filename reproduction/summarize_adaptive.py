"""Aggregate paired wall-clock ratios for the two demand-retention trials."""
import json
from pathlib import Path
from statistics import median
import sys


def summarize(rows):
    modes = ["flush", "fifo", "demand"]
    start = 821
    if "grace" in rows[0]["times_ns"]:
        modes.append("grace")
        start = 831
    if len(rows) != 36:
        raise ValueError("expected 36 cells")
    for graph in ("envo", "pato"):
        for kind in ("moving", "fixed", "switch"):
            group = [r for r in rows if r["graph"] == graph and r["kind"] == kind]
            if sorted(r["seed"] for r in group) != list(range(start, start+6)):
                raise ValueError("missing or duplicate seed")
            ratios = {}
            for mode in modes[1:]:
                if any(len(r["times_ns"][k]) != 2 * len(modes)
                       for r in group for k in ("flush", mode)):
                    raise ValueError("wrong repetition count")
                values = [median(r["times_ns"][mode]) / median(r["times_ns"]["flush"])
                          for r in group]
                ratios[mode] = [round(median(values), 3), sum(v < 1 for v in values)]
            yield graph, kind, ratios


if __name__ == "__main__":
    for item in summarize([json.loads(s) for s in Path(sys.argv[1]).read_text().splitlines()]):
        print(json.dumps(item))
