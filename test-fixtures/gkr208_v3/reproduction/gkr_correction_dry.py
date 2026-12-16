"""#208 private IPC rehearsal only. Never a timing or admission command."""
from dataclasses import asdict, fields
from datetime import date
from hashlib import sha1, sha256
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = "reproduction.gkr_correction_dry"
REV = "cdecf3ae6f8b79691694122b3ff0859bb7a20f91"
BLOBS = {
    "logistream/core/gkr.py": "271a9858066bd8af55b5dc78db2db3fea84ef1d8",
    "reproduction/gkr_correction_dev.py": "75b2038b3a7c649c3c8348cfeea1a23cce69e0ab",
    "reproduction/gkr_correction_calibration.py": "f8ac86a5e812b1e43f97dd58493e0593d88ee8ef",
    "reproduction/gkr_correction_routes_dev.py": "19b1abaf74b7fe784ced60eae690e8428cdd143e",
}
ROUTES = ("direct", "full", "limited", "lazy")
SOURCES = ("scan", "rid")
PROBE = "ce252e86da6bc0be62ef7221dffbe31f0248f6f1b86fc6adce3c4d29ab27edd1"
CELL = dict(length=6, density=8, scope="local", mode="matched")
INPUT = "463bf072928746313dc91ad61055cd39947a54a0662688e8791ddabb1828594e"
# Complete ordered output of direct on this calibration cell, NOT a new oracle.
DIRECT = "f3a2a81174b62be9c29d0abde96a3e0d819238c90ab3751bfdb72c5635d24679"


def encode(obj):
    def typed(o):
        if isinstance(o, date):
            return o.isoformat()
        return {"@": type(o).__name__, **{f.name: getattr(o, f.name) for f in fields(o)}}
    return json.dumps(obj, default=typed, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def digest(obj):
    return sha256(encode(obj)).hexdigest()


def freeze():
    for path, expected in BLOBS.items():
        data = (ROOT / path).read_bytes()
        if sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != expected:
            raise ValueError("source")
    from reproduction import gkr_correction_calibration as cal
    batches = tuple(cal.stream(**CELL))
    if digest([cal.manifest(**CELL), batches]) != INPUT:
        raise ValueError("input")
    return batches


def generation(store):
    return store, store._ids, len(store.log)


def resolve(tag, store, q, rid):
    """Resolution only. Source identity uses the unmodified append-only Store."""
    original, index, size = tag
    if original is not store or index is not store._ids or size != len(store.log) or size != len(index):
        raise ValueError("wrong source generation")
    row = index[rid]
    if row.rid != rid or row.known_at > q.t_known:
        raise ValueError("source not visible")
    return row.evidence


def child(route, source="scan"):
    if source not in SOURCES:
        raise ValueError("unknown source control")
    batches = freeze()
    from reproduction import gkr_correction_dev as base, gkr_correction_routes_dev as routes
    work = dict(source_log_rows=0, source_id_lookups=0)

    def observe(store, q):
        if source == "scan":
            work["source_log_rows"] += len(store.log)
            return base.observe(store, q)
        tag = generation(store)
        result = base.evaluate(store, q)  # identical evaluator and _snapshot
        sources = tuple(resolve(tag, store, q, rid) for rid in result.deps)
        work["source_id_lookups"] += len(sources)
        return dict(asdict(result), sources=sources)

    # Both controls use the same route (including writes, history and cache).
    with patch.object(routes, "stream", return_value=iter(batches)), patch.object(routes, "observe", observe):
        result = routes.run_calibration(route, **CELL)
    return dict(route=route, source=source, runner=sha256(Path(__file__).read_bytes()).hexdigest(),
                input_sha256=INPUT, source_work=work, **result)


# Independent fixed-cell contract, not inferred from a successful child.
# Lowercase subject = older knowledge date. Day 1 instead rereads current A.
# Full refreshes all three; local updates affect only A, then only B.
STEPS = ((0, 3, "ABCA", "ABC"), (3, 2, "ABCa", "A"),
         (5, 1, "BCAb", "B"), (6, 1, "BCAb", "B"),
         (7, 1, "BCAb", "B"), (8, 1, "BCAb", "B"))
KINDS = dict(d="direct", o="history", h="hit", m="miss")
PATTERNS = {
    "direct": ("dddddddd", "dddodddo"),
    "full": ("hhhhhhhh", "hhhohhho"),
    "limited": ("hhhhhhhh", "hhhohhho"),
    "lazy": ("mmmhhhhh", "mhhohhho"),
}


def contract(route):
    trace = []
    for step, (copied, appended, requests, affected) in enumerate(STEPS):
        # Day 1 starts empty; all current subjects are filled before day 2.
        invalidated = "" if not step or route == "direct" else (
            "ABC" if route == "full" else affected)
        refreshed = {"full": "ABC", "limited": affected}.get(route, "")
        reads = [[who.upper(), KINDS[k]] for who, k in
                 zip(requests * 2, PATTERNS[route][bool(step)], strict=True)]
        trace.append(dict(copied=copied, appended=appended, invalidated=list(invalidated),
                          refreshed=list(refreshed), reads=reads))
    return dict(trace=trace, lazy_unfilled=[])


def counts(trace):
    paths = [p for step in trace for _, p in step["reads"]]
    refreshed = sum(len(s["refreshed"]) for s in trace)
    return dict(current=len(paths) - paths.count("history"), history=paths.count("history"),
                copied=sum(s["copied"] for s in trace), appended=sum(s["appended"] for s in trace),
                invalidated=sum(len(s["invalidated"]) for s in trace), eager_refresh=refreshed,
                lazy_refill=paths.count("miss"), hits=paths.count("hit"),
                current_direct=paths.count("direct"),
                recomputed=refreshed + sum(p in ("miss", "direct", "history") for p in paths))


def expected_source_work(source, trace, answers):
    """Count independent from the observer meter; one current answer per eager subject."""
    scans = ids = pos = 0
    for step in trace:
        n = len(step["reads"])
        current = {}
        for (person, path), answer in zip(step["reads"], answers[pos:pos+n], strict=True):
            if path != "history":
                current.setdefault(person, answer)
            if path in ("history", "miss", "direct"):
                scans += step["copied"] + step["appended"]
                ids += len(answer["deps"])
        for person in step["refreshed"]:
            scans += step["copied"] + step["appended"]
            ids += len(current[person]["deps"])
        pos += n
    return dict(source_log_rows=scans if source == "scan" else 0,
                source_id_lookups=ids if source == "rid" else 0)


def strict_json(raw):
    def reject(x):
        raise ValueError("non-integer JSON numeric token")

    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate JSON key")
        return obj

    # This fixed fixture has no floating point fields. In particular reject
    # NaN/Infinity and exponents that would otherwise overflow to Infinity.
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=reject, parse_float=reject)


def launch(route, source):
    return subprocess.run([sys.executable, "-B", "-E", "-S", "-m", MODULE,
                           "--dry-child", route, source],
                          cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True)


def report(*, dry_run=False, source="scan"):
    if source not in (*SOURCES, "both"):
        raise ValueError("unknown source control")
    rows = []
    for b in range(4):
        # Width 4 Williams order per source; alternate which source runs first.
        sources = (SOURCES[::-1] if b % 2 else SOURCES) if source == "both" else (source,)
        for lane, mode in enumerate(sources):
            for s, k in enumerate((0, 1, 3, 2)):
                rows.append(dict(block=b, lane=lane, slot=s, route=ROUTES[(b+k) % 4], source=mode,
                                 status="blocked", reason="plan_only", exit_code=None,
                                 answer_sha256=None))
    runner = sha256(Path(__file__).read_bytes()).hexdigest()
    contracts = {route: digest(contract(route)) for route in ROUTES}
    out = dict(schema="gkr-dry-208-v3", timing_allowed=False,
               environment_gate="not_implemented", revision=REV, blobs=BLOBS,
               runner_sha256=runner, cell=CELL, input_sha256=INPUT, direct_sha256=DIRECT,
               source_control=source, source_probe_sha256=PROBE,
               plan_sha256=digest([(r["block"], r["lane"], r["slot"], r["route"], r["source"])
                                   for r in rows]), rows=rows)
    out["trace_contract_sha256"] = contracts
    out["pairs_checked"] = 0
    if not dry_run:
        return out
    try:
        freeze()
    except (OSError, ImportError, ValueError, TypeError):
        for row in rows:
            row["reason"] = "preflight"
        return out
    previous, paired = {}, {}
    for row in rows:
        row.update(status="failed", reason="spawn")
        try:
            route, mode = row["route"], row["source"]
            proc = launch(route, mode)
            row.update(exit_code=proc.returncode, reason="child_exit",
                       stdout_sha256=sha256(proc.stdout).hexdigest())
            if proc.returncode:
                continue
            row["reason"] = "payload"
            data = strict_json(proc.stdout)
            row["reason"] = "schema"
            if type(data) is not dict or set(data) != {
                    "route", "source", "runner", "input_sha256", "answers",
                    "trace", "lazy_unfilled", "source_work"}:
                continue
            row["reason"] = "identity"
            if (data["route"], data["source"], data["runner"], data["input_sha256"]) != (
                    route, mode, runner, INPUT):
                continue
            row["reason"] = "answer"
            answer = digest(data["answers"])
            row.update(input_sha256=INPUT, answer_sha256=answer)
            if answer != DIRECT:
                continue
            row["reason"] = "trace"
            evidence = {key: data[key] for key in ("trace", "lazy_unfilled")}
            trace = digest(evidence)
            row["trace_sha256"] = trace
            if trace != contracts[route]:
                continue
            row["reason"] = "source_work"
            work = expected_source_work(mode, data["trace"], data["answers"])
            if encode(data["source_work"]) != encode(work):
                continue
            # Compare the whole answer/trace contract within a route across both controls.
            row["reason"] = "control_pair"
            semantic = digest((answer, trace))
            pair = row["block"], route
            if paired.get(pair, semantic) != semantic:
                continue
            # Compare repetitions of the same route and source control.
            row["reason"] = "repeat"
            fingerprint = digest(data)
            if previous.setdefault((route, mode), fingerprint) != fingerprint:
                continue
            row.update(counts(data["trace"]), lazy_unfilled=data["lazy_unfilled"],
                       unknown=sum(a["status"] == "UNKNOWN" for a in data["answers"]),
                       **work, semantic_sha256=semantic, payload_sha256=fingerprint,
                       status="ok", reason=None)
            out["pairs_checked"] += int(pair in paired)
            paired[pair] = semantic
        except (OSError, TypeError, KeyError, ValueError, RecursionError):
            continue
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "--dry-child" and args[1] in ROUTES and args[2] in SOURCES:
        sys.stdout.buffer.write(encode(child(args[1], args[2])))
    elif (len(args) in (1, 2) and args[0] in ("--plan", "--dry-run")
          and (len(args) == 1 or args[1] in (*SOURCES, "both"))):
        dry_run = args[0] == "--dry-run"
        result = report(dry_run=dry_run, source=args[1] if len(args) == 2 else "scan")
        sys.stdout.buffer.write(encode(result) + b"\n")
        if dry_run and any(r["status"] != "ok" for r in result["rows"]):
            raise SystemExit(1)
    else:
        raise SystemExit("use --plan or --dry-run, optionally followed by scan, rid or both")
