"""Summarize fresh Linux release processes; no acceptance thresholds."""
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys


def summarize(binary, route, width):
    raw = subprocess.check_output([binary, route, str(width)], timeout=15)
    row = json.loads(raw)
    samples = sorted(row["ns"])
    prepare = row.pop("prepare_ns")
    row["prepare_samples_ns"] = prepare
    n = 36 * width
    observed = (row["builds"], row["rebinds"], row["hits"])
    expected = (4, 32, n - 36) if route == "reuse" else (n, 0, 0)
    if observed != expected or len(samples) != n or len(prepare) != n:
        raise ValueError("unexpected request accounting")
    if not 0 < row["positive"] < n or row["rss_kib"] <= 0:
        raise ValueError("missing status or memory data")
    return dict(row, route=route, width=width, queries=n,
                p50_ns=samples[math.ceil(n * .50) - 1],
                p95_ns=samples[math.ceil(n * .95) - 1],
                total_ns=sum(samples), prepare_ns=sum(prepare))


def main(binary):
    rows = []
    for width in (1, 8):
        for trial in range(3):
            modes = ["rebuild", "reuse"]
            if (trial + (width == 8)) % 2:
                modes.reverse()
            pair = [summarize(binary, mode, width) for mode in modes]
            if pair[0]["positive"] != pair[1]["positive"]:
                raise ValueError("route disagreement")
            rows.extend(dict(r, trial=trial) for r in pair)
    source = Path("rust/semantic-kernel/examples/varied_revisions.rs")
    print(json.dumps(dict(base="bdbca96e11a0d38a445d106877c6cac2fd03f1bb",
                          example_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                          rustc=subprocess.check_output(["rustc", "-Vv"], text=True),
                          rows=rows), separators=(",", ":")))


if __name__ == "__main__":
    main(sys.argv[1])
