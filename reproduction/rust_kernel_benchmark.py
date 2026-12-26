"""Pilot: equal-workload release timings and whole-process peak RSS on Linux."""
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import tempfile

MODES = ("scan", "all", "demand", "bounded", "prepared_all", "prepared_demand")
CASES = ((64, 0, "hit"), (64, 512, "hit"), (128, 1024, "miss"))
REPEATS = 20
PROCESSES = 3
FIELDS = ("setup_ns", "infer_ns", "verify_ns", "drop_ns", "proof_nodes", "workspace_bytes")
GNU_TIME = "/usr/bin/time"


def require_gnu_time(path=GNU_TIME):
    # Fail before the release build unless path is an executable GNU time (#516).
    # Checks the "time (GNU Time)" line of --version; the -f/-o options used
    # below are not exercised here.
    message = (f"GNU time is required at {path} for peak RSS and CPU time "
               "(for example, the Debian/Ubuntu package 'time')")
    if not (os.path.isfile(path) and os.access(path, os.X_OK)):
        raise RuntimeError(message)
    try:
        proc = subprocess.run([path, "--version"], capture_output=True, text=True,
                              timeout=10)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(message) from error
    if proc.returncode != 0 or not proc.stdout.startswith("time (GNU Time)"):
        raise RuntimeError(message + "; found a non-GNU time")


def main():
    require_gnu_time()
    root = Path(__file__).resolve().parents[1]
    crate = root / "rust/semantic-kernel"
    subprocess.run(["cargo", "+1.85.1", "build", "--locked", "--offline", "--release",
                    "--example", "benchmark"], cwd=crate, check=True)
    # Respect cargo's default target directory explicitly for this pilot.
    binary = crate / "target/release/examples/benchmark"
    if os.environ.get("CARGO_TARGET_DIR"):
        raise RuntimeError("pilot expects the default Cargo target directory")
    print("BENCH_ENV", json.dumps({"seed": 20261212, "processes": PROCESSES,
                                   "repeats": REPEATS, "modes": MODES,
                                   "cases": CASES}, sort_keys=True), flush=True)
    subprocess.run(["lscpu"], check=True)
    jobs = [(case, mode, i) for case in CASES for mode in MODES for i in range(PROCESSES)]
    random.Random(20261212).shuffle(jobs)
    records = []
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "time.txt"
        for case, mode, replica in jobs:
            n, noise, kind = case
            proc = subprocess.run(
                [GNU_TIME, "-f", "%M %U %S", "-o", str(path), str(binary),
                 mode, str(n), str(noise), kind, str(REPEATS)],
                check=True, text=True, capture_output=True, timeout=120)
            values = list(map(int, proc.stdout.strip().split("\t")))
            assert len(values) == len(FIELDS)
            rss, user, system = path.read_text().split()
            record = dict(zip(FIELDS, values))
            record.update(chain=n, distractors=noise, kind=kind, mode=mode, replica=replica,
                          rss_kib=int(rss), user_s=float(user), sys_s=float(system))
            assert record["rss_kib"] > 0
            assert (record["proof_nodes"] > 0) == (kind == "hit")
            records.append(record)
            print("BENCH_RAW", json.dumps(record, sort_keys=True), flush=True)
    for n, noise, kind in CASES:
        summary = {}
        for mode in MODES:
            subset = [r for r in records if (r["chain"], r["distractors"], r["kind"], r["mode"])
                      == (n, noise, kind, mode)]
            assert len(subset) == PROCESSES
            summary[mode] = {
                "setup_ns_median": statistics.median(r["setup_ns"] for r in subset),
                "query_ns_median": statistics.median(
                    (r["infer_ns"] + r["verify_ns"] + r["drop_ns"]) / REPEATS for r in subset),
                "amortized_ns_median": statistics.median(
                    (r["setup_ns"] + r["infer_ns"] + r["verify_ns"] + r["drop_ns"]) / REPEATS
                    for r in subset),
                "rss_kib_median": statistics.median(r["rss_kib"] for r in subset),
                "cpu_s_median": statistics.median(r["user_s"] + r["sys_s"] for r in subset),
                "workspace_bytes": subset[0]["workspace_bytes"],
                "proof_nodes_per_query": subset[0]["proof_nodes"] / REPEATS,
            }
        # Descriptive only: point-estimate frontier, no uncertainty/adoption claim.
        frontier = [m for m, v in summary.items() if not any(
            other["query_ns_median"] <= v["query_ns_median"] and
            other["rss_kib_median"] <= v["rss_kib_median"] and
            (other["query_ns_median"] < v["query_ns_median"] or
             other["rss_kib_median"] < v["rss_kib_median"])
            for k, other in summary.items() if k != m)]
        print("BENCH_SUMMARY", json.dumps({"case": [n, noise, kind], "modes": summary,
                                          "pilot_frontier": frontier}, sort_keys=True))
    assert len(records) == len(MODES) * len(CASES) * PROCESSES
    print(f"PASS benchmark pilot: {len(records)} processes; no timing threshold or default change")


if __name__ == "__main__":
    main()
