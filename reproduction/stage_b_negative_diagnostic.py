"""Exploratory #69 diagnosis of Stage B cell H negatives (not a new test set)."""
import argparse
from collections import Counter
import gzip
import hashlib
import io
import json
from pathlib import Path
from statistics import median

from logistream.core.demand_core import Index
from logistream.core.guided_search import search
from logistream.core.proof_tasks import Config, generate, least_model

ARCHIVE_BLOB = "7498ea7644269d2f92f0e478e071b0a558cbdf2d"
SOURCE_REF = "e07179c82a71a120e75bffbe689d17acc152eb3d"
CONFIG = Config(depth=6, branch=2, distractors=3, constants=24)
BUDGET = 16
ROOT = Path(__file__).resolve().parents[1]


def read_h_slice(path):
    data = Path(path).read_bytes()
    digest = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    if digest != ARCHIVE_BLOB:
        raise ValueError("unexpected archive blob")
    rows, selected = 0, {}
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        for line in stream:
            row = json.loads(line)
            rows += 1
            if (row["cell"], row["route"]) != ("H", "slice"):
                continue
            i = row["index"]
            if (type(i) is not int or not 0 <= i < 500 or i in selected
                    or row.get("seed") is not None or row.get("depth") is not None
                    or row["expected"] not in ("VERIFIED", "NONDERIVED")
                    or row["status"] not in (row["expected"], "UNKNOWN")):
                raise ValueError("invalid H slice row")
            selected[i] = (row["expected"], row["status"])
    if rows != 216000 or set(selected) != set(range(500)):
        raise ValueError("incomplete archive")
    return selected


def negative_case(snap, query, budget):
    """Return counters only after independent label and exact evaluator agree."""
    closure = least_model(snap)
    if query in closure:
        raise ValueError("not a negative")
    # Each guided firing adds one new atom. This finite bound suffices for
    # saturation; it is NOT an execution-time or memory limit.
    full = search(snap, query, budget=len(snap.rules))
    bounded = search(snap, query, budget=budget)
    status, _, demand = Index(snap).checked(query)
    if full.status != "NONDERIVED" or status != "NONDERIVED":
        raise ValueError("complete evaluators disagree")
    if full.firings != len(closure - snap.facts):
        raise ValueError("full closure count mismatch")
    predicted = "UNKNOWN" if full.firings > budget else "NONDERIVED"
    if bounded.status != predicted:
        raise ValueError("bounded saturation mismatch")
    return {
        "bounded_status": bounded.status,
        "all_rules": len(snap.rules),
        "full_firings": full.firings,
        "demand_rules": demand["selected_rules"],
        "demand_firings": demand["fired"],
        "demand_slice_body_visits": demand["slice_body_visits"],
        "demand_forward_body_visits": demand["forward_body_visits"],
    }


def audit(path):
    saved = read_h_slice(path)
    negatives, unresolved = [], []
    labels = Counter()
    for i in range(500):
        task = generate("test", i, CONFIG)
        gold, archived = saved[i]
        independently_positive = task.query in least_model(task.snapshot)
        if gold != ("VERIFIED" if independently_positive else "NONDERIVED"):
            raise ValueError("regenerated label disagrees with archive")
        labels[gold] += 1
        if independently_positive:
            continue
        record = negative_case(task.snapshot, task.query, BUDGET)
        if record["bounded_status"] != archived:
            raise ValueError("negative archived status disagrees with replay")
        record["index"] = i
        negatives.append(record)
        if archived == "UNKNOWN":
            unresolved.append(record)
    def describe(key):
        values = [r[key] for r in unresolved]
        return {"min": min(values), "median": median(values), "max": max(values)}
    keys = ("all_rules", "full_firings", "demand_rules", "demand_firings",
            "demand_slice_body_visits", "demand_forward_body_visits")
    return {
        "status": "EXPLORATORY",
        "archive_blob": ARCHIVE_BLOB,
        "source_ref": SOURCE_REF,
        "cell": "H",
        "budget_firings": BUDGET,
        "labels": dict(labels),
        "negatives_checked": len(negatives),
        "archived_unknown_negatives": len(unresolved),
        "unresolved_summary": {key: describe(key) for key in keys},
        "negative_rows": negatives,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path,
                        default=ROOT / "results/stage-b/test-rows.jsonl.gz")
    args = parser.parse_args()
    print(json.dumps(audit(args.archive), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
