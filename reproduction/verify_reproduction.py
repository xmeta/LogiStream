"""Compare all result fields except environment metadata; reject missing or extra fields."""

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAVED = ROOT / "results"
REPRO = ROOT / "reproduced"


def compare(a, b, path="$"):
    if type(a) is not type(b):
        raise AssertionError(f"{path}: type mismatch")
    if isinstance(a, dict):
        if a.keys() != b.keys():
            raise AssertionError(f"{path}: keys differ")
        return sum(
            compare(a[k], b[k], path + "." + k)
            for k in a
            if not (path == "$" and k == "environment")
        )
    if isinstance(a, list):
        if len(a) != len(b):
            raise AssertionError(f"{path}: length mismatch")
        return sum(compare(x, y, f"{path}[{i}]") for i, (x, y) in enumerate(zip(a, b)))
    if isinstance(a, float):
        if (
            not math.isfinite(a)
            or not math.isfinite(b)
            or not math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-10)
        ):
            raise AssertionError(f"{path}: {a} != {b}")
    elif a != b:
        raise AssertionError(f"{path}: {a} != {b}")
    return 1


def _load_result(path, label):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{label}: duplicate JSON field")
            result[key] = value
        return result

    return json.loads(path.read_bytes(), object_pairs_hook=unique_object)


def verify(job, folder=REPRO):
    if job.baseline is None:
        return
    saved = _load_result(SAVED / job.baseline, "saved result")
    actual = _load_result(folder / job.output, "reproduced result")
    count = compare(saved, actual)
    print(f"PASS {job.baseline}: {count} scalar fields (environment excluded)")


if __name__ == "__main__":
    if __package__:
        from .reference import JOBS
    else:  # Support python reproduction/verify_reproduction.py
        from reference import JOBS

    for job in JOBS:
        verify(job)
