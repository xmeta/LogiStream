"""Validate recorded block structure and logical counts, without timing in CI."""
import json
from itertools import permutations

from reproduction.recheck_admission_dev import (
    ARMS, REPEATS, ROOT, history, inputs, preflight, summary,
)


def check(rows, cells):
    for row, (name, mode, specs, expected) in zip(rows, cells, strict=True):
        _, stats = preflight(specs, mode, expected)
        history.require((row["series"], row["mode"], row["requests"], row["repeats"])
                        == (name, mode, len(specs), REPEATS) and row["stats"] == stats,
                        "cell or logical counts")
        blocks = row["wall_cpu_ns"]
        history.require(sorted(map(tuple, blocks)) == sorted(permutations(ARMS)), "order balance")
        for block in blocks:
            for pair in block.values():
                history.require(len(pair) == 2 and all(type(v) is int and v > 0 for v in pair),
                                "wall/cpu pair")


def load(run):
    path = ROOT / "results" / f"recheck-admission-{run}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


if __name__ == "__main__":
    cells = list(inputs())
    runs = [load(i) for i in (1, 2)]
    for rows in runs:
        check(rows, cells)
    for a, b in zip(*runs, strict=True):
        print(a["series"][0], a["mode"], *(
            "/".join(f"{summary(row, arm)[metric]:.3f}" for row in (a, b))
            for arm, metric in (("blind", 0), ("one", 0), ("four", 0), ("four", 1))))
