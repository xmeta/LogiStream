"""#69: run one method on one condition in its own process, under the protocol's limits.

    python -m reproduction.neural_crossover_run dev --conditions C00,H --limit 20 --out runs.jsonl

Only the dev split. The confirmation run on the test split needs the frozen protocol, the
decision code and the owner's approval, and is not reachable from this command.

Limits (docs/neural-crossover-protocol.md): RLIMIT_AS 4 GiB for the whole process, 100 ms per
query, 900 s per run.

- The 100 ms limit is enforced in two ways. ITIMER_REAL raises in Python code, but only between
  bytecodes, so native code (PyTorch, for instance) can run past it: that is a soft stop. The
  limit itself is the boundary: any query whose measured time reaches 100 ms is UNKNOWN, even if
  the method returned a decision (``over_limit``), and its measured time is kept.
- The 900 s limit is hard: the parent kills the child, which nothing in the child can delay.

The child writes one JSON line per query as it goes, so the queries finished before an abnormal
end are kept. ``read_rows`` keeps every complete line, drops only an unfinished last line, and
reports a damaged complete line as abnormal. Queries not reached are UNKNOWN and charged 100 ms
each by ``summarize``, which keeps measured times and penalties in separate fields; the parent's
monotonic clock gives the run's total wall time, from which the preparation time of a run that
died while preparing is taken. A query interrupted by the alarm leaves no outcome, so its check
work and rejected evidence are not known (``None``; counted as ``rejected_unknown``).

S-rust's process is started by the child, inside its memory limit (a separate process, with
a limit of its own), and is replaced after an interrupted query; the replacement is timed and
recorded apart (``restart_ns``), after the query's own record, with its start, end or failure
on record. The two processes' peaks are recorded apart (``peak_rss_kib``,
``children_peak_rss_kib``); their sum at any one moment is not measured, so H2 compares no
memory. The child runs in a session of its own, so the 900 s stop ends
both. The parent builds the Rust example before the runs.

``rounds`` runs every method on one condition in five rounds, in an order drawn anew for each
round, one timed process at a time, and records the environment (the fields of
``evidence_cost.environment``, plus NumPy and PyTorch). The environment is read again before
each condition is written; if anything differs, nothing more is written or decided.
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


_armed = False  # the alarm raises only inside the measured call, never in the bookkeeping


def _alarm(signum, frame):
    if _armed:
        raise QueryTimeout


def child(method, condition, split, indices, seed, budget, out_path):
    """Body of the measured process: prepare once, then answer each query under the alarm."""
    global _armed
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

    write({"kind": "start"})
    t0 = time.perf_counter_ns()
    if method in M.LEARNED:
        scorer = M.LearnedScorer(seed)
    elif method == "S-rust":  # the parent built it; the process starts here, inside the limit
        scorer = M.RustSolver(M.rust_binary(build=False))
    else:
        scorer = None
    write({"kind": "prepare", "ns": time.perf_counter_ns() - t0})
    signal.signal(signal.SIGALRM, _alarm)
    for i in indices:
        task = nc.task(condition, split, i)
        _ = task.snapshot.identity  # same cold start for every method: identity outside the timer
        line = M.encode(task) if method == "S-rust" else None  # S-rust's input, made ahead
        timeout = False
        start = time.perf_counter_ns()
        try:
            _armed = True
            signal.setitimer(signal.ITIMER_REAL, QUERY_NS / 1e9)
            o = M.answer(method, task, scorer, budget, line)
        except QueryTimeout:
            o, timeout = None, True
        finally:
            _armed = False
            signal.setitimer(signal.ITIMER_REAL, 0)
        ns = time.perf_counter_ns() - start
        over = not timeout and ns >= QUERY_NS  # returned, but past the limit: not a decision
        gold = "VERIFIED" if oracle(task.snapshot, task.query) else "NONDERIVED"
        status = "UNKNOWN" if timeout or over else o.status
        write({"kind": "query", "index": i, "fingerprint": task.fingerprint, "gold": gold,
               "status": status, "ns": ns, "timeout": timeout, "over_limit": over,
               "returned": None if timeout else o.status,
               "false_acceptance": status not in ("UNKNOWN", gold),
               "phases": {} if timeout else o.ns, "route": [] if timeout else o.route,
               "check_ticks": None if timeout else o.check_ticks,
               # An interrupted query leaves no outcome: its checks and rejections are unknown.
               "rejected": None if timeout else o.rejected})
        if timeout and method == "S-rust":
            # The late answer is still on its way: a new process, timed and recorded apart, after
            # the query itself is on record, so a failed or stopped restart loses no measurement.
            write({"kind": "restart_start", "index": i})
            t1 = time.perf_counter_ns()
            try:
                scorer.restart()
            except Exception as e:
                write({"kind": "restart_failed", "index": i, "ns": time.perf_counter_ns() - t1,
                       "error": f"{type(e).__name__}: {e}"[:300]})
                raise
            write({"kind": "restart", "index": i, "ns": time.perf_counter_ns() - t1})
    if method == "S-rust":
        scorer.close()
    write({"kind": "end", "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
           # the Rust process, reaped above; 0 for the Python methods
           "children_peak_rss_kib": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss})
    out.close()


def read_rows(text):
    """The complete JSON lines of a child's output. An unfinished last line (no newline: the
    process was stopped while writing it) is dropped; a complete line that does not parse is
    damage, reported as the second value."""
    lines = text.split("\n")
    complete, tail = lines[:-1], lines[-1]  # tail is "" when the text ends with a newline
    rows, damaged = [], None
    for n, line in enumerate(complete):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            damaged = damaged or f"damaged record on line {n + 1}"
    return rows, damaged, bool(tail)


def spawn(method, condition, split, indices, seed=0, budget=16, timeout=RUN_SECONDS):
    """Run ``child`` in a fresh process. Returns (rows, abnormal, wall_ns): abnormal is None or
    why the process did not end normally (timeout, signal, exit code, damaged record), wall_ns
    the parent's monotonic time from start to end."""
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
        t0 = time.monotonic_ns()
        # A session of its own, so that a timeout stops the child and anything it started
        # (S-rust's process) together.
        p = subprocess.Popen(args, env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, start_new_session=True)
        try:
            _, err = p.communicate(timeout=timeout)
            if p.returncode != 0:
                abnormal = f"exit {p.returncode}: {err.strip().splitlines()[-1:] or ''}"
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            abnormal = "run timeout"
        wall_ns = time.monotonic_ns() - t0
        rows, damaged, _ = read_rows(path.read_text(encoding="utf-8")) if path.exists() else ([], None, False)
        if damaged:
            abnormal = f"{abnormal}; {damaged}" if abnormal else damaged
        if not any(r.get("kind") == "end" for r in rows) and abnormal is None:
            abnormal = "no end record"
        return rows, abnormal, wall_ns


def summarize(rows, abnormal, indices, wall_ns=None):
    """Measured totals, kept apart from the protocol's penalties for queries a failed run did not
    reach. ``prepare_ns`` is measured by the child; when the child died before reporting it, the
    preparation is taken as the parent's wall time of the run (``prepare_source`` says which),
    since no query had started."""
    queries = [r for r in rows if r.get("kind") == "query"]
    done = {r["index"] for r in queries}
    prepare = next((r["ns"] for r in rows if r.get("kind") == "prepare"), None)
    source = "child"
    if prepare is None:
        prepare, source = (wall_ns, "parent_wall") if wall_ns is not None else (None, "unknown")
    missing = [i for i in indices if i not in done]
    restarts = [r["ns"] for r in rows if r.get("kind") in ("restart", "restart_failed")]
    started = sum(r.get("kind") == "restart_start" for r in rows)
    ended = sum(r.get("kind") in ("restart", "restart_failed") for r in rows)
    return {
        "abnormal": abnormal,
        "run_wall_ns": wall_ns,
        "prepare_ns": prepare,
        "prepare_source": source,
        "measured_query_ns": sum(r["ns"] for r in queries),
        "restart_ns": sum(restarts),  # S-rust only: part of the total, apart from the queries
        "restarts": len(restarts),
        "restart_failures": sum(r.get("kind") == "restart_failed" for r in rows),
        "restart_unfinished": started - ended,  # stopped while restarting: its time is unknown
        "penalty_ns": QUERY_NS * len(missing),
        "unreached": len(missing),
        "decided": sum(r["status"] in ("VERIFIED", "NONDERIVED") for r in queries),
        "timeouts": sum(r["timeout"] for r in queries),
        "over_limit": sum(r.get("over_limit", False) for r in queries),
        "false_acceptances": sum(r["false_acceptance"] for r in queries),
        "rejected_evidence": sum(r.get("rejected") or 0 for r in queries),
        "rejected_unknown": sum(r.get("rejected") is None for r in queries),
        "queries": len(indices),
    }


ROUNDS = 5
OUTPUT = "results/neural-crossover/dev-runs.jsonl"


def _torch():
    """What fixes the PyTorch build: version, the CUDA it was built for, whether a GPU is
    visible (the protocol runs on the CPU), the thread count the scorer sets, and the hash of
    the shared library that runs the arithmetic."""
    try:
        import torch
    except ImportError:
        return None
    from hashlib import sha256
    lib = Path(torch.__file__).parent / "lib" / "libtorch_cpu.so"
    return {"version": torch.__version__, "cuda_build": torch.version.cuda,
            "cuda_available": torch.cuda.is_available(),
            "config": sha256(torch.__config__.show().encode()).hexdigest(),
            "libtorch_cpu": sha256(lib.read_bytes()).hexdigest() if lib.exists() else None}


def _rustc():
    try:
        return subprocess.run(("rustc", "+1.85.1", "-vV"), capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def environment(output=OUTPUT, binary=None):
    """``evidence_cost.environment``'s fields (rustc, and the hash of S-rust's ``binary`` when
    it is run), plus the Python executable, NumPy and PyTorch. The study's own output is not a
    change."""
    from hashlib import sha256
    from reproduction import evidence_cost as E
    import numpy
    return dict(commit=E.git("rev-parse", "HEAD"), changes=changes(output),
                host=E.digest(E.identity()), system=E.read("/etc/os-release"),
                kernel=[platform.system(), platform.release(), platform.version(), platform.machine()],
                python=platform.python_version(),
                executable=sha256(Path(sys.executable).resolve().read_bytes()).hexdigest(),
                numpy=numpy.__version__, torch=_torch(), rustc=_rustc(),
                binary=sha256(Path(binary).read_bytes()).hexdigest() if binary else None,
                processors=E.processors(), memory=E.memory())


def _status_entries():
    """``git status --porcelain=v1 -z`` as (code, raw path bytes): paths come unquoted, so a
    name with spaces or non-ASCII characters is read as it is. A rename or copy entry is
    followed by its source path, kept as an entry of its own."""
    out = subprocess.run(("git", "status", "--porcelain=v1", "-z", "--untracked-files=all"),
                         cwd=ROOT, capture_output=True, check=True).stdout
    parts = out.split(b"\0")
    entries, i = [], 0
    while i < len(parts) and parts[i]:
        code, path = parts[i][:2], parts[i][3:]
        entries.append((code, path))
        if code[:1] in (b"R", b"C"):
            i += 1
            entries.append((b"<-", parts[i]))
        i += 1
    return entries


def changes(output=OUTPUT):
    """None for a clean checkout; otherwise a digest of what differs from the commit (the
    tracked diff and the untracked files with their bytes), so that another edit on top of a
    dirty tree is another environment. The study's own output is not a change. An untracked
    path that is not a readable file stops the run (fail closed) rather than be hashed blind."""
    from hashlib import sha256
    entries = [(c, p) for c, p in _status_entries() if not (c == b"??" and p == output.encode())]
    if not entries:
        return None
    h = sha256()
    h.update(subprocess.run(("git", "diff", "--binary", "HEAD"), cwd=ROOT, capture_output=True,
                            check=True).stdout)
    for code, path in sorted(entries):
        h.update(code + b" " + path + b"\0")
        if code == b"??":
            f = ROOT / os.fsdecode(path)
            try:
                if not f.is_file() or f.is_symlink():
                    raise OSError("not a regular file")
                h.update(f.read_bytes())
            except OSError as e:
                raise SystemExit(f"cannot hash the untracked {os.fsdecode(path)!r}: {e}")
    return h.hexdigest()


SCHEMA = 1  # of an output line; a line written under another schema is not resumed


def settings(methods, rounds, limit, seed, budget):
    """Everything besides the environment that has to be the same for a run to be resumed."""
    return {"schema": SCHEMA, "methods": sorted(methods), "rounds": rounds, "limit": limit,
            "seed": seed, "budget": budget}


def round_order(condition, r, methods):
    """The order of the methods in round ``r``: fixed by the condition and the round, so a
    rerun draws the same orders, and different from round to round."""
    from random import Random
    return Random(json.dumps(["neural-crossover", condition, r])).sample(sorted(methods), len(methods))


def rounds(condition, indices, methods, seed, budget, rounds=ROUNDS, run=None):
    """Every method on one condition, ``rounds`` times, one timed process at a time."""
    run = run or spawn
    out = []
    for r in range(rounds):
        for position, method in enumerate(round_order(condition, r, methods)):
            rows, abnormal, wall_ns = run(method, condition, "dev", indices, seed, budget)
            out.append({"round": r, "position": position, "method": method,
                        **summarize(rows, abnormal, indices, wall_ns), "rows": rows})
    return out


def written(path, env, setting, indices):
    """Conditions already in ``path`` from the same environment and settings, each over the
    same queries (``indices(condition)``). Anything else is refused before the file is touched;
    only then is an unfinished last line (an interrupted write) dropped, so that condition runs
    again."""
    if not path.exists():
        return set()
    text = path.read_text(encoding="utf-8")
    whole = text[:text.rfind("\n") + 1]
    rows = [json.loads(line) for line in whole.splitlines()]
    for r in rows:
        if r.get("environment") != env:
            raise SystemExit("the output belongs to another environment")
        if r.get("settings") != setting:
            raise SystemExit("the output was written with other settings")
        if r.get("indices") != indices(r["condition"]):
            raise SystemExit(f"the output holds other queries for {r['condition']}")
        want = {(n, m) for n in range(setting["rounds"]) for m in setting["methods"]}
        got = [(s.get("round"), s.get("method")) for s in r.get("runs", ())]
        if sorted(got) != sorted(want) or any(s.get("queries") != len(r["indices"]) for s in r["runs"]):
            raise SystemExit(f"the output's record of {r['condition']} is incomplete")
    if whole != text:
        path.write_text(whole, encoding="utf-8", newline="\n")
    return {r["condition"] for r in rows}


def main(argv=None):
    from reproduction import neural_crossover_methods as M
    from reproduction import neural_crossover_tasks as nc
    ap = argparse.ArgumentParser()
    ap.add_argument("split", choices=["dev"])
    ap.add_argument("--conditions", default=",".join(n for n, _, _ in nc.conditions()))
    ap.add_argument("--methods", default=",".join(M.METHODS))
    ap.add_argument("--limit", type=int, default=nc.PER_CONDITION["dev"])
    ap.add_argument("--seed", type=int, default=M.DEFAULT_SEED)
    ap.add_argument("--budget", type=int, default=M.DEFAULT_BUDGET)
    ap.add_argument("--rounds", type=int, default=ROUNDS)
    ap.add_argument("--out", default=OUTPUT)
    a = ap.parse_args(argv)
    methods = a.methods.split(",")
    if sorted(set(methods)) != sorted(methods) or not set(methods) <= set(M.METHODS):
        raise SystemExit("methods: each of " + ", ".join(M.METHODS) + " at most once")
    conditions = a.conditions.split(",")
    known = {n for n, _, _ in nc.conditions()}
    if len(set(conditions)) != len(conditions) or not set(conditions) <= known:
        raise SystemExit("conditions: each of " + ", ".join(sorted(known)) + " at most once")
    if a.rounds < 1 or not 1 <= a.limit <= nc.PER_CONDITION["dev"] or a.budget < 0:
        raise SystemExit(f"rounds at least 1, limit from 1 to {nc.PER_CONDITION["dev"]}, budget at least 0")
    path = ROOT / a.out if not Path(a.out).is_absolute() else Path(a.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    rel = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else a.out
    binary = M.rust_binary() if "S-rust" in methods else None
    env = environment(rel, binary)
    setting = settings(methods, a.rounds, a.limit, a.seed, a.budget)

    def queries(cond):
        return list(nc.index_range(cond, "dev"))[:a.limit]
    done = written(path, env, setting, queries)
    for cond in conditions:
        if cond in done:
            continue
        indices = queries(cond)
        runs = rounds(cond, indices, methods, a.seed, a.budget, a.rounds)
        if environment(rel, binary) != env:
            raise SystemExit(f"the environment changed during {cond}; nothing written")
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"environment": env, "settings": setting, "condition": cond,
                                "indices": indices, "runs": runs}, sort_keys=True) + "\n")
        for s in runs:
            print(cond, s["round"], s["method"], {k: s[k] for k in ("decided", "queries", "timeouts",
                                                  "over_limit", "false_acceptances", "abnormal")},
                  f"{(s['measured_query_ns'] + s['penalty_ns']) / 1e6 / len(indices):.3f} ms/query")
    return 0


if __name__ == "__main__":
    sys.exit(main())
