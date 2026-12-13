"""Re-fit both frozen role panels. Only use the public synthetic archives."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sys

import numpy as np

from logistream.experiments.role_controls import run_seed
from reproduction.learning_pilot import git
from reproduction.role_controls import summary


def compare(original, replica, followup):
    for rows in (original, replica):
        summary(rows, followup)
    metrics = dict(cells=0, counts=0, max_weight_delta=0., key_hash_changes=0, route_hash_changes=0)
    for expected, actual in zip(original, replica, strict=True):
        if actual["data"] != expected["data"]:
            raise ValueError("input drift")
        for field, metric in (("keys", "key_hash_changes"), ("routes", "route_hash_changes")):
            if expected[field].keys() != actual[field].keys():
                raise ValueError("missing table")
            metrics[metric] += sum(actual[field][k] != v for k, v in expected[field].items())
        if followup:
            for condition in ("independent", "correlated"):
                if expected["setup"][condition]["banks"] != actual["setup"][condition]["banks"]:
                    raise ValueError("assignment drift")
        for a, b in zip(expected["rows"], actual["rows"], strict=True):
            if any(a[k] != b[k] for k in ("condition", "route", "correct")):
                raise ValueError("wrong cell or counts")
            delta = float(np.abs(np.subtract(a["weights"], b["weights"])).max())
            if not delta <= 1e-10:
                raise ValueError("weight tolerance exceeded")
            metrics["max_weight_delta"] = max(metrics["max_weight_delta"], delta)
            metrics["cells"] += 1
            metrics["counts"] += len(b["correct"])
    return metrics


def run(folder):
    if os.environ.get("OPENBLAS_NUM_THREADS") != "1" or np.__version__ != "2.3.5":
        raise ValueError("use NumPy 2.3.5 and OPENBLAS_NUM_THREADS=1")
    if git("status", "--porcelain"):
        raise ValueError("clean checkout required")
    folder.mkdir(parents=True, exist_ok=False)
    blas = np.show_config(mode="dicts")["Build Dependencies"]["blas"]
    cpu = platform.processor()
    if sys.platform.startswith("linux"):
        cpu = next((s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                    if s.startswith("model name")), cpu)
    meta = dict(head=git("rev-parse", "HEAD"), tree=git("rev-parse", "HEAD^{tree}"),
                system=platform.platform(), cpu=cpu, python=platform.python_version(),
                machine=platform.machine(), numpy=np.__version__, blas=blas["name"],
                version=blas.get("version"), configuration=blas.get("openblas configuration"),
                openblas_threads_env=1, veclib_threads_env=os.environ.get("VECLIB_MAXIMUM_THREADS"))
    try:
        for followup, name in enumerate(("role-controls", "role-minimum")):
            raw = Path(f"results/{name}.json").read_bytes()
            original = json.loads(raw)["runs"]
            seeds = range(201, 221) if followup else range(101, 121)
            rows = [run_seed(seed, bool(followup)) for seed in seeds]
            actual = json.dumps(rows, allow_nan=False, separators=(",", ":")).encode()
            (folder / f"{name}.json").write_bytes(actual)
            meta[name] = dict(original=sha256(raw).hexdigest(), replay=sha256(actual).hexdigest())
            meta[name].update(compare(original, rows, followup))
        if git("rev-parse", "HEAD") != meta["head"] or git("diff", "HEAD", "--name-only"):
            raise ValueError("source changed")
        meta["status"] = "pass"
    except BaseException as error:
        meta.update(status="failed", error=str(error))
        raise
    finally:
        (folder / "manifest.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        print(json.dumps(meta))


def verify(folder, root=Path("results")):
    """Re-check a saved replay folder against the frozen archives; return its manifest."""
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if manifest.get("status") != "pass":
        raise ValueError(f"{folder}: status {manifest.get('status')!r}")
    for followup, name in enumerate(("role-controls", "role-minimum")):
        expected = (root / f"{name}.json").read_bytes()
        actual = (folder / f"{name}.json").read_bytes()
        metrics = compare(json.loads(expected)["runs"], json.loads(actual), followup)
        if manifest[name] != dict(metrics, original=sha256(expected).hexdigest(),
                                  replay=sha256(actual).hexdigest()):
            raise ValueError(f"{folder}: manifest does not match {name}.json")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="check one or more saved replay folders")
    parser.add_argument("folders", metavar="FOLDER", nargs="+")
    args = parser.parse_args(argv)
    if any(not path.strip() for path in args.folders):
        parser.error("FOLDER must not be blank")
    if not args.verify:
        if len(args.folders) != 1:
            parser.error("replay requires exactly one output folder")
        run(Path(args.folders[0]))
        return
    for path in args.folders:
        m = verify(Path(path))
        print(path, m["system"], m.get("machine", ""), m["blas"], "pass")


if __name__ == "__main__":
    main()
