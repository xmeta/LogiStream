"""Validate both paired runs and render descriptive ratios, without timing."""
import json

from reproduction.recheck_admission_dev import ROOT
from reproduction.recheck_bypass_dev import ratios, verify


def table():
    runs = []
    for i in (1, 2):
        path = ROOT / "results" / f"recheck-bypass-{i}.jsonl"
        rows = list(map(json.loads, path.read_text().splitlines()))
        verify(rows)
        runs.append(rows)
    for a, b in zip(*runs, strict=True):
        values = [a["series"][0], a["mode"]]
        for arm in ("consecutive", "alternate"):
            for metric in (0, 1):
                values.append("/".join(f"{ratios(row, arm)[metric]:.3f}" for row in (a, b)))
        yield "|" + "|".join(values) + "|"


if __name__ == "__main__":
    print(*table(), sep="\n")
