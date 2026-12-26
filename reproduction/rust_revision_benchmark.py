"""Paired-block pilot for revision workloads. No performance gate."""
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import tempfile

from reproduction.rust_kernel_benchmark import GNU_TIME, require_gnu_time

MODES = ("prepared_all", "prepared_demand", "rebuild", "incremental")
CASES = (("local", 1), ("local", 16), ("global", 1), ("global", 16))
BLOCKS = 9
UPDATES = 12
FIELDS = ("setup_ns", "update_ns", "infer_ns", "verify_ns", "drop_ns", "teardown_ns",
          "positives", "proof_nodes", "retained", "invalidated", "rule_visits")
TIMES = FIELDS[:6]


def frontier(summary, metric):
    return [m for m, v in summary.items() if not any(
        o[metric] <= v[metric] and o["rss_kib"] <= v["rss_kib"]
        and (o[metric] < v[metric] or o["rss_kib"] < v["rss_kib"])
        for k, o in summary.items() if k != m)]


def paired_ratio(rows, baseline, mode, metric, seed):
    # Ratio baseline/candidate in matching randomized blocks. Descriptive
    # bootstrap percentile interval of the median ratio; not a host-level CI.
    ratios = [rows[(b, baseline)][metric] / rows[(b, mode)][metric]
              for b in range(BLOCKS)]
    rng = random.Random(seed)
    samples = sorted(statistics.median(rng.choices(ratios, k=BLOCKS)) for _ in range(2000))
    return {"median": statistics.median(ratios), "p025": samples[50], "p975": samples[1949]}


def main():
    require_gnu_time()
    root = Path(__file__).resolve().parents[1]
    crate = root / "rust/semantic-kernel"
    if os.environ.get("CARGO_TARGET_DIR"):
        raise RuntimeError("pilot expects default Cargo target directory")
    subprocess.run(["cargo", "+1.85.1", "build", "--locked", "--offline",
                    "--release", "--example", "revision_benchmark"], cwd=crate, check=True)
    binary = crate / "target/release/examples/revision_benchmark"
    rng = random.Random(20261214)
    print("REV_ENV", json.dumps({"seed": 20261214, "blocks": BLOCKS, "updates": UPDATES,
                                 "cases": CASES, "modes": MODES, "bootstrap": 2000}), flush=True)
    subprocess.run(["lscpu"], check=True)
    records = {}
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "time.txt"
        for block in range(BLOCKS):
            cases = list(CASES)
            rng.shuffle(cases)
            for kind, queries in cases:
                modes = list(MODES)
                rng.shuffle(modes)
                for mode in modes:
                    proc = subprocess.run(
                        [GNU_TIME, "-f", "%M %U %S", "-o", str(path), str(binary),
                         mode, kind, str(queries)], check=True, text=True,
                        capture_output=True, timeout=120)
                    values = list(map(int, proc.stdout.strip().split("\t")))
                    assert len(values) == len(FIELDS) and all(v >= 0 for v in values)
                    row = dict(zip(FIELDS, values))
                    rss, user, system = path.read_text().split()
                    expected = sum(
                        (kind == "local" or step % 2 == 1) if j % 3 == 0 else
                        (kind == "global" or step % 2 == 1) if j % 3 == 1 else False
                        for step in range(UPDATES) for j in range(queries))
                    assert row["positives"] == expected
                    assert row["proof_nodes"] >= expected
                    row.update(block=block, kind=kind, queries=queries, mode=mode,
                               rss_kib=int(rss), cpu_s=float(user) + float(system),
                               total_ns=sum(row[k] for k in TIMES),
                               query_ns=row["infer_ns"] + row["verify_ns"] + row["drop_ns"])
                    assert row["total_ns"] > 0 and row["rss_kib"] > 0
                    records[(kind, queries, block, mode)] = row
                    print("REV_RAW", json.dumps(row, sort_keys=True), flush=True)
    for ci, (kind, queries) in enumerate(CASES):
        rows = {(b, m): records[(kind, queries, b, m)]
                for b in range(BLOCKS) for m in MODES}
        metrics = (*TIMES, "total_ns", "query_ns", "rss_kib", "cpu_s", "proof_nodes",
                   "retained", "invalidated", "rule_visits")
        summary = {m: {k: statistics.median(rows[(b, m)][k] for b in range(BLOCKS))
                       for k in metrics} for m in MODES}
        ratios = {m: {metric: paired_ratio(rows, "incremental", m, metric, 410 + ci)
                      for metric in ("total_ns", "rss_kib")}
                  for m in MODES if m != "incremental"}
        # ratio >1 means alternative uses less time/RSS than incremental.
        print("REV_SUMMARY", json.dumps({"case": [kind, queries], "modes": summary,
              "total_rss_frontier": frontier(summary, "total_ns"),
              "query_rss_frontier": frontier(summary, "query_ns"),
              "incremental_over_other": ratios}, sort_keys=True), flush=True)
    assert len(records) == BLOCKS * len(CASES) * len(MODES)
    print(f"PASS revision benchmark: {len(records)} processes; paired exploratory intervals")


if __name__ == "__main__":
    main()
