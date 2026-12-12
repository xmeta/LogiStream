"""Summarize compact CPU pilot records, including negative results."""
import json
import math
from pathlib import Path

import numpy as np


def summarize(rows, archive):
    weights = {r["seed"]: r["weights"] for r in archive if not r["lm"]}
    if len(rows) != 5 or {r["seed"] for r in rows} != set(range(11, 16)):
        raise ValueError("missing or repeated fit")
    conditions = {"iid", "held", "swap", "random", "long", "128", "512", "overwrite"}
    workloads = ("1-iid", "1-128", "128-iid", "128-128")
    for row in rows:
        if (weights[row["seed"]] != row["weights"] or set(row["scores"]) != conditions
                or set(row["timings"]) != set(workloads) or row["head"] != rows[0]["head"]):
            raise ValueError("unpaired inputs")
    result = {}
    for model in ("original", "left", "gram"):
        scores = [s[model] for row in rows for s in row["scores"].values()]
        for s in scores:
            if (not math.isfinite(s["error"]) or s["error"] < 0 or
                    any(type(s[k]) is not int or not 0 <= s[k] <= 128 for k in ("changed", "correct"))):
                raise ValueError("invalid output comparison")
        times = {}
        for workload in workloads:
            batches = [r["timings"][workload][model] for r in rows]
            if any(len(b) != 11 or any(type(t) is not int or t <= 0 for t in b) for b in batches):
                raise ValueError("incomplete timing")
            times[workload] = (np.percentile(batches, [50, 95]) / 1e6).tolist()
        result[model] = dict(changed=sum(s["changed"] for s in scores),
                             max_error=max(s["error"] for s in scores), milliseconds=times)
    return result


if __name__ == "__main__":
    def read(path):
        return list(map(json.loads, Path(path).read_bytes().splitlines()))

    print(json.dumps(summarize(read("results/compact-v1.jsonl"),
                               read("results/pilot-v1/role.jsonl")), indent=2))
