"""Run and reaggregate docs/role-controls.md from the repository root."""
import json
import os
from pathlib import Path
import platform
import sys

import numpy as np

from logistream.experiments.role_controls import FOLLOWUP, KEYS, ROUTES, SPLITS, run_seed
from reproduction.learning_pilot import git


def summary(runs, followup=False):
    seeds = range(201, 221) if followup else range(101, 121)
    routes = FOLLOWUP if followup else ROUTES
    if [r["seed"] for r in runs] != list(seeds):
        raise ValueError("wrong seed panel")
    raw = {(r["seed"], v["condition"], v["route"]): v for r in runs for v in r["rows"]}
    expected = {(s, k, r) for s in seeds for k in KEYS for r in routes}
    if set(raw) != expected or sum(len(r["rows"]) for r in runs) != len(expected):
        raise ValueError("incomplete or duplicate cells")
    for row in raw.values():
        if (set(row["correct"]) != set(SPLITS[1:]) or
                any(type(x) is not int or not 0 <= x <= 512 for x in row["correct"].values()) or
                np.shape(row["weights"]) != (8, 8) or not np.isfinite(row["weights"]).all()):
            raise ValueError("invalid cell")
    picks = np.random.default_rng(45201 if followup else 45101).integers(20, size=(10000, 20))
    result = {}
    for key in KEYS:
        panel = {route: np.array([[raw[s, key, route]["correct"][split] for split in SPLITS[1:]]
                                  for s in seeds]) / 512 for route in routes}
        delta = panel["minimum"] - panel["role"] if followup else panel["role"] - panel["flip"]
        ci = np.percentile(delta[:, 2 if followup else 0][picks].mean(axis=1), [1.25, 98.75])
        result[key] = dict(means={k: a.mean(axis=0).tolist() for k, a in panel.items()},
                           delta=delta.mean(axis=0).tolist(),
                           **{("long_interval" if followup else "iid_interval"): ci.tolist()})
    return result


def run(path, followup):
    if git("status", "--porcelain") or os.getenv("OPENBLAS_NUM_THREADS") != "1":
        raise ValueError("clean checkout and OPENBLAS_NUM_THREADS=1 required")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        seeds = range(201, 221) if followup else range(101, 121)
        runs = [run_seed(seed, followup) for seed in seeds]
        report = summary(runs, followup)
        json.dump(dict(head=git("rev-parse", "HEAD"), tree=git("rev-parse", "HEAD^{tree}"),
                       python=platform.python_version(), numpy=np.__version__, cpu=platform.processor(),
                       runs=runs, summary=report), f, allow_nan=False)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--followup", action="store_true")
    args = parser.parse_args()
    run(args.path, args.followup)
