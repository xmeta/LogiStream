"""Audit the archived development run without importing PyTorch."""
from hashlib import sha256
import json
from pathlib import Path

from reproduction.learning_pilot import KINDS, summarize


def check(folder):
    meta = json.loads((folder / "manifest.json").read_bytes())
    if (meta["status"] != "finished" or meta["device"] != "cpu" or
            meta["threads"] != 1 or meta["dtype"] != "float32" or
            any(len(bytes.fromhex(meta[key])) != 20 for key in ("head", "tree"))):
        raise ValueError("incomplete pilot")
    rows = []
    for kind in KINDS:
        data = (folder / (kind + ".jsonl")).read_bytes()
        if sha256(data).hexdigest() != meta[kind]:
            raise ValueError("raw log mismatch")
        for line in data.splitlines():
            row = json.loads(line)
            if row["kind"] != kind or row["rss_bytes"] <= 0:
                raise ValueError("invalid worker log")
            rows.append(row)
    if summarize(rows) != meta["summary"]:
        raise ValueError("summary mismatch")
    return meta["summary"]


if __name__ == "__main__":
    print(check(Path("results/pilot-v1")))
