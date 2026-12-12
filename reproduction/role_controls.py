"""Run and reaggregate docs/role-controls.md from the repository root."""
import json
import os
from pathlib import Path
import platform
import sys

import numpy as np

from logistream.experiments.role_controls import KEYS, ROUTES, SPLITS, run_seed
from reproduction.learning_pilot import git


def summary(runs):
    if [r["seed"] for r in runs] != list(range(101, 121)):
        raise ValueError("wrong seed panel")
    raw = {(r["seed"], v["condition"], v["route"]): v for r in runs for v in r["rows"]}
    if len(raw) != 240 or sum(len(r["rows"]) for r in runs) != 240:
        raise ValueError("incomplete or duplicate cells")
    for row in raw.values():
        if (set(row["correct"]) != set(SPLITS[1:]) or
                any(type(x) is not int or not 0 <= x <= 512 for x in row["correct"].values()) or
                np.shape(row["weights"]) != (8, 8) or not np.isfinite(row["weights"]).all()):
            raise ValueError("invalid cell")
    picks = np.random.default_rng(45101).integers(20, size=(10000, 20))
    result = {}
    for key in KEYS:
        panel = {route: np.array([[raw[s, key, route]["correct"][split] for split in SPLITS[1:]]
                                  for s in range(101, 121)]) / 512 for route in ROUTES}
        delta = panel["role"] - panel["flip"]
        ci = np.percentile(delta[:, 0][picks].mean(axis=1), [1.25, 98.75])
        result[key] = dict(means={k: a.mean(axis=0).tolist() for k, a in panel.items()},
                           delta=delta.mean(axis=0).tolist(), iid_interval=ci.tolist())
    return result


def run(path):
    if git("status", "--porcelain") or os.getenv("OPENBLAS_NUM_THREADS") != "1":
        raise ValueError("clean checkout and OPENBLAS_NUM_THREADS=1 required")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        runs = [run_seed(seed) for seed in range(101, 121)]
        report = summary(runs)
        json.dump(dict(head=git("rev-parse", "HEAD"), tree=git("rev-parse", "HEAD^{tree}"),
                       python=platform.python_version(), numpy=np.__version__, cpu=platform.processor(),
                       runs=runs, summary=report), f, allow_nan=False)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
