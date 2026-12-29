"""#69: run one method on one condition in its own process, under the protocol's limits.

    python -m reproduction.neural_crossover_run dev --conditions C00,H --limit 20 --out runs.jsonl

Only the dev split. The confirmation run on the test split needs the frozen protocol, the
decision code and the owner's approval, and is not reachable from this command.

Limits (docs/neural-crossover-protocol.md): RLIMIT_AS 4 GiB for the whole process, 100 ms per
query (ITIMER_REAL; the measured time up to the interruption, stopping delay included, is
kept), 900 s per run (the parent stops the child). The child writes one JSON line per query as
it goes, so the queries finished before an abnormal end are kept. Queries not reached are
UNKNOWN and charged 100 ms each by the summary, not here: this file records only what was
measured, and ``summarize`` adds the penalties separately.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import resource
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
AS_BYTES = 4 << 30
QUERY_NS = 100_000_000
RUN_SECONDS = 900


class QueryTimeout(Exception):
    pass


def _alarm(signum, frame):
    raise QueryTimeout


def child(method, condition, split, indices, seed, budget, out_path):
    """Body of the measured process: prepare once, then answer each query under the alarm."""
    if split != "dev":
        raise SystemExit("only the dev split")
    resource.setrlimit(resource.RLIMIT_AS, (AS_BYTES, AS_BYTES))
    if resource.getrlimit(resource.RLIMIT_AS) != (AS_BYTES, AS_BYTES):
        raise RuntimeError("memory limit not applied")
    from logistream.core.proof_tasks import oracle
    from reproduction import neural_crossover_methods as M
    from reproduction import neural_crossover_tasks as nc
    out = open(out_path, "w", encoding="utf-8")

    def write(row):
        out.write(json.dumps(row, sort_keys=True) + "\n")
        out.flush()

    t0 = time.perf_counter_ns()
    scorer = M.LearnedScorer(seed) if method in M.LEARNED else None
    write({"kind": "prepare", "ns": time.perf_counter_ns() - t0})
    signal.signal(signal.SIGALRM, _alarm)
    for i in indices:
        task = nc.task(condition, split, i)
        _ = task.snapshot.identity  # same cold start for every method: identity outside the timer
        timeout = False
        start = time.perf_counter_ns()
        signal.setitimer(signal.ITIMER_REAL, QUERY_NS / 1e9)
        try:
            o = M.answer(method, task, scorer, budget)
        except QueryTimeout:
            o, timeout = None, True
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        ns = time.perf_counter_ns() - start
        gold = "VERIFIED" if oracle(task.snapshot, task.query) else "NONDERIVED"
        status = "UNKNOWN" if timeout else o.status
        write({"kind": "query", "index": i, "fingerprint": task.fingerprint, "gold": gold,
               "status": status, "ns": ns, "timeout": timeout,
               "false_acceptance": status not in ("UNKNOWN", gold),
               "phases": {} if timeout else o.ns, "route": [] if timeout else o.route,
               "check_ticks": 0 if timeout else o.check_ticks})
    write({"kind": "end", "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss})
    out.close()


def spawn(method, condition, split, indices, seed=0, budget=16, timeout=RUN_SECONDS):
    """Run ``child`` in a fresh process. Returns (rows, abnormal) where abnormal is None or the
    reason the process did not end normally (timeout, signal, exit code)."""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "rows.jsonl"
        args = [sys.executable, "-I", "-c",
                "import sys; sys.path.insert(0, sys.argv[1]);"
                "from reproduction.neural_crossover_run import child;"
                "import json; child(*json.loads(sys.argv[2]))",
                str(ROOT), json.dumps([method, condition, split, list(indices), seed, budget, str(path)])]
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "OMP_NUM_THREADS": "1",
               "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
        abnormal = None
        try:
            p = subprocess.run(args, env=env, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
            if p.returncode != 0:
                abnormal = f"exit {p.returncode}: {p.stderr.strip().splitlines()[-1:] or ''}"
        except subprocess.TimeoutExpired:
            abnormal = "run timeout"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] \
            if path.exists() else []
        if not any(r["kind"] == "end" for r in rows) and abnormal is None:
            abnormal = "no end record"
        return rows, abnormal


def summarize(rows, abnormal, indices):
    """Measured totals plus the protocol's penalties for queries a failed run did not reach."""
    queries = [r for r in rows if r["kind"] == "query"]
    done = {r["index"] for r in queries}
    prepare = next((r["ns"] for r in rows if r["kind"] == "prepare"), None)
    missing = [i for i in indices if i not in done]
    return {
        "abnormal": abnormal,
        "prepare_ns": prepare,
        "measured_query_ns": sum(r["ns"] for r in queries),
        "penalty_ns": QUERY_NS * len(missing),
        "unreached": len(missing),
        "decided": sum(r["status"] in ("VERIFIED", "NONDERIVED") for r in queries),
        "timeouts": sum(r["timeout"] for r in queries),
        "false_acceptances": sum(r["false_acceptance"] for r in queries),
        "invalid": sum(r["status"] == "INVALID" for r in queries),
        "queries": len(indices),
    }


def environment():
    def git(*a):
        return subprocess.run(("git", *a), cwd=ROOT, capture_output=True, text=True).stdout.strip()
    import numpy
    try:
        import torch
        torch_version = torch.__version__
    except ImportError:
        torch_version = None
    return {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain")),
            "python": platform.python_version(), "numpy": numpy.__version__, "torch": torch_version,
            "machine": platform.machine(), "system": platform.platform()}


def main(argv=None):
    from reproduction import neural_crossover_methods as M
    from reproduction import neural_crossover_tasks as nc
    ap = argparse.ArgumentParser()
    ap.add_argument("split", choices=["dev"])
    ap.add_argument("--conditions", default=",".join(n for n, _, _ in nc.conditions()))
    ap.add_argument("--methods", default=",".join(M.METHODS))
    ap.add_argument("--limit", type=int, default=nc.PER_CONDITION)
    ap.add_argument("--seed", type=int, default=M.DEFAULT_SEED)
    ap.add_argument("--budget", type=int, default=M.DEFAULT_BUDGET)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "environment", **environment()}) + "\n")
        for cond in a.conditions.split(","):
            indices = list(nc.index_range(cond, "dev"))[:a.limit]
            for method in a.methods.split(","):
                rows, abnormal = spawn(method, cond, "dev", indices, a.seed, a.budget)
                s = summarize(rows, abnormal, indices)
                f.write(json.dumps({"kind": "run", "condition": cond, "method": method,
                                    "seed": a.seed, "budget": a.budget, **s, "rows": rows}) + "\n")
                print(cond, method, {k: s[k] for k in ("decided", "queries", "timeouts",
                                                         "false_acceptances", "abnormal")},
                      f"{(s['measured_query_ns'] + s['penalty_ns']) / 1e6 / len(indices):.3f} ms/query")
    return 0


if __name__ == "__main__":
    sys.exit(main())
