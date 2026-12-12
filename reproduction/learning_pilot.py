"""Run in a clean checkout with optional torch 2.11 and psutil installed."""
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

import numpy as np

KINDS = ("role", "shared", "gated", "shuffle", "transformer")
SEEDS = range(11, 16)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def worker(kind):
    import psutil
    import torch
    from logistream.experiments.learning import train, evaluate, language, TRAIN, TEST

    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    for seed in SEEDS:
        for lm in (False, True):
            model, stats = train(kind, seed, lm)
            result = language(model) if lm else evaluate(model, seed)
            mem = psutil.Process().memory_info()
            print(json.dumps(dict(kind=kind, seed=seed, lm=lm, torch=torch.__version__,
                                  rss_bytes=mem.rss, peak_bytes=getattr(mem, "peak_wset", None),
                                  sentences=hashlib.sha256(TRAIN + b"\0" + TEST).hexdigest(),
                                  metrics=result, **stats), allow_nan=False), flush=True)


def summarize(rows):
    table = {(r["kind"], r["seed"], r["lm"]): r for r in rows}
    expected = {(k, s, lm) for k in KINDS for s in SEEDS for lm in (True, False)}
    if set(table) != expected or len(rows) != len(expected):
        raise ValueError("missing or duplicate runs")
    for (kind, seed, lm), r in table.items():
        if (type(seed) is not int or type(lm) is not bool or
                r["data"] != table["role", seed, lm]["data"] or
                len(r["curve"]) != (30 if lm else 100) or
                not np.isfinite(r["curve"]).all() or r["seconds"] <= 0 or
                len(bytes.fromhex(r["weights"])) != 32):
            raise ValueError("invalid run or unmatched training data")
        if lm:
            for n in ("32", "128"):
                m = r["metrics"][n]
                if not 0 <= m["bpb"] < np.inf or not np.isclose(2**m["bpb"], m["perplexity"]):
                    raise ValueError("invalid LM result")
        else:
            for name in ("iid", "held", "swap", "random", "long"):
                c = r["metrics"][name]["correct"]
                if type(c) is not int or not 0 <= c <= 128:
                    raise ValueError("invalid count")
    scores = {k: [table[k, s, False]["metrics"]["iid"]["correct"] / 128 for s in SEEDS]
              for k in KINDS}
    diff = np.subtract(scores["role"], scores["shared"])
    samples = np.random.default_rng(20261213).choice(diff, (10000, len(diff))).mean(1)
    return dict(iid=scores, paired=diff.tolist(), mean=float(diff.mean()),
                interval=np.quantile(samples, [.025, .975]).tolist())


def run(out):
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("clean checkout required")
    out.mkdir(parents=True, exist_ok=False)
    meta = dict(head=git("rev-parse", "HEAD"), tree=git("rev-parse", "HEAD^{tree}"),
                python=sys.version, platform=platform.platform(), cpu=platform.processor(),
                numpy=np.__version__, device="cpu", threads=1, dtype="float32", status="started")
    manifest = out / "manifest.json"
    manifest.write_text(json.dumps(meta, indent=2))
    rows = []
    try:
        for kind in KINDS:
            raw = out / (kind + ".jsonl")
            with raw.open("w") as f, (out / (kind + ".log")).open("w") as err:
                subprocess.run([sys.executable, "-m", "reproduction.learning_pilot", "--worker", kind],
                               stdout=f, stderr=err, timeout=900, check=True)
            meta[kind] = hashlib.sha256(raw.read_bytes()).hexdigest()
            rows.extend(map(json.loads, raw.read_text().splitlines()))
            print(kind, "finished", flush=True)
        if git("rev-parse", "HEAD") != meta["head"] or git("diff", "HEAD", "--name-only"):
            raise RuntimeError("checkout changed")
        meta.update(summary=summarize(rows), status="finished")
    except BaseException as exc:
        meta.update(status="failed", error=str(exc))
        raise
    finally:
        manifest.write_text(json.dumps(meta, indent=2, allow_nan=False))
    print(meta["summary"])


if __name__ == "__main__":
    if sys.argv[1] == "--worker":
        worker(sys.argv[2])
    else:
        run(Path(sys.argv[1]))
