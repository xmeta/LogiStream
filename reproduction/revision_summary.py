"""Render per-cell medians from the frozen revision study."""
from collections import Counter
from itertools import product
import json
from statistics import median
import sys

from reproduction.revision_forest import ORDERS


def summarize(rows):
    cells = list(product((256, 2048), (1, 16), (True, False)))
    if [(r["length"], r["count"], r["fixed"], r["seed"]) for r in rows] != [
            (*cell, seed) for cell in cells for seed in range(101, 107)]:
        raise ValueError("unexpected panel")
    totals = Counter()
    for start in range(0, len(rows), 6):
        group = rows[start:start + 6]
        for r in group:
            runs = r["runs"]
            if (tuple(runs) != ORDERS[r["seed"] - 101] or
                    sum(r["labels"].values()) != r["length"] * r["count"] or
                    runs["fresh"]["builds"] != r["length"] * r["count"] or
                    len({m["history_bytes"] for m in runs.values()}) != 1 or
                    any(type(m["ns"]) is not int or m["ns"] <= 0 for m in runs.values())):
                raise ValueError("incomplete or inconsistent run")
            totals.update(r["labels"])
        ratios = [r["runs"]["retain"]["ns"] / r["runs"]["flush"]["ns"] for r in group]

        def triple(field, scale):
            return "/".join(f"{median(r['runs'][route][field] for r in group)/scale:.2f}"
                            for route in ORDERS[0])

        print(group[0]["length"], group[0]["count"], group[0]["fixed"],
              triple("ns", 1e6), round(median(ratios), 3), sum(x < 1 for x in ratios),
              triple("p95_ns", 1000), triple("peak", 1024), triple("builds", 1),
              group[0]["runs"]["fresh"]["history_bytes"])
    print(totals, totals.total(), sum(r["length"] - 1 for r in rows))


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf8") as f:
        summarize(json.load(f)["rows"])
