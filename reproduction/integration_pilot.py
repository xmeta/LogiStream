"""Run the bounded system and replay sweep from a clean checkout."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import platform
import random
import sys
import tempfile
import time

import numpy as np

from logistream.core.ledger import DOMAIN, GENESIS, Ledger, parse, solve
from logistream.experiments.integration import neural_rank, reachable, reconstruct, replay_delta, scenario
from reproduction.learning_pilot import git

ROUTES = ("direct", "random", "target", "role", "shared", "gated", "transformer", "sqlite")


def measure(seed, route, models, folder):
    import psutil
    records, text = scenario(seed)
    raw = json.dumps(list(map(asdict, records))).encode()
    db = folder / f"{seed}.db"
    start = time.perf_counter_ns()
    cpu = time.process_time_ns()
    if route == "sqlite":
        store = Ledger(db)
        try:
            tip = store.append(GENESIS, records)
        finally:
            store.close()
        store = Ledger(db)
        try:
            snap, _, _ = store.read(tip)
        finally:
            store.close()
    else:
        snap, tip = reconstruct(records)
    query = parse(text, "ancestor")
    rank = None
    if route in models:
        rank = neural_rank(models[route], snap, query)
    elif route == "random":
        rng = random.Random(seed)
        rank = lambda rule: rng.random()
    elif route == "target":
        rank = lambda rule: rule[0][2] != query[2]
    result = solve(snap, tip, text, rank)
    checked = result.recheck(snap, tip, text)
    cpu = time.process_time_ns() - cpu
    elapsed = time.perf_counter_ns() - start
    expected = "VERIFIED" if reachable(snap, query) else "NONDERIVED"
    mem = psutil.Process().memory_info()
    return dict(seed=seed, route=route, status=result.status, expected=expected, checked=checked,
                ns=elapsed, cpu_ns=cpu, bytes=len(raw)+len(text), disk=db.stat().st_size if route == "sqlite" else 0,
                rss=mem.rss, peak=getattr(mem, "peak_wset", None), checks=result.checks, attempts=result.attempts,
                depth=result.depth, identity=snap.identity, tip=tip, proof_nodes=len(result.proof))


def replay(seed, model):
    import torch
    rng = random.Random(seed)
    pairs = [(i % len(DOMAIN), rng.randrange(8)) for i in range(32)]
    cut = seed % len(pairs)
    revised = pairs[:cut] + pairs[cut+1:]
    with torch.no_grad():
        ids = torch.tensor([[x for x, y in revised] + [q] for q in range(8)])
        vals = torch.tensor([[y for x, y in revised] + [8]] * 8)
        expected = model.features(ids, vals)[:, -1]
        for period in (1, 4, 33):
            start = time.perf_counter_ns()
            actual, prefix, size = replay_delta(model, pairs, revised, period)
            elapsed = time.perf_counter_ns() - start
            yield dict(seed=seed, period=period, prefix=prefix, bytes=size, ns=elapsed,
                       error=(actual - expected).abs().max().item())


def summary(rows, traces):
    if len(rows) != 20 * len(ROUTES) or len(traces) != 60:
        raise ValueError("incomplete sweep")
    if {(t["seed"], t["period"]) for t in traces} != {(s, p) for s in range(20) for p in (1, 4, 33)}:
        raise ValueError("invalid replay grid")
    if any(not 0 <= t["error"] <= 1e-6 for t in traces):
        raise ValueError("replay mismatch")
    for r in rows:
        if (type(r["seed"]) is not int or r["expected"] not in ("VERIFIED", "NONDERIVED")
                or r["status"] not in ("VERIFIED", "NONDERIVED", "UNKNOWN")
                or type(r["checked"]) is not bool
                or (r["checked"] and r["status"] != "VERIFIED")):
            raise ValueError("invalid outcome")
    for seed in range(20):
        group = [r for r in rows if r["seed"] == seed]
        if ({r["route"] for r in group} != set(ROUTES) or
                len({(r["tip"], r["identity"], r["expected"]) for r in group}) != 1):
            raise ValueError("unpaired traces")
    result = {}
    for route in ROUTES:
        group = [r for r in rows if r["route"] == route]
        result[route] = dict(
            correct=sum(r["status"] == r["expected"] and
                        (r["status"] != "VERIFIED" or r["checked"]) for r in group),
            false_accept=sum(r["status"] == "VERIFIED" and
                             (not r["checked"] or r["expected"] != "VERIFIED") for r in group),
            unknown=sum(r["status"] == "UNKNOWN" for r in group),
            ms=np.percentile([r["ns"]/1e6 for r in group], [50, 95]).tolist())
    return result


def run(folder):
    import torch
    from logistream.experiments.learning import train
    if git("status", "--porcelain"):
        raise ValueError("clean checkout required")
    folder.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    models, weights = {}, {}
    for name in ("role", "shared", "gated", "transformer"):
        models[name], stats = train(name, 11, False)
        weights[name] = stats["weights"]
    rows, traces = [], []
    with tempfile.TemporaryDirectory() as tmp:
        for seed in range(20):
            routes = list(ROUTES)
            random.Random(2000+seed).shuffle(routes)
            for route in routes:
                rows.append(measure(seed, route, models, Path(tmp)))
            traces.extend(replay(seed, models["role"]))
    data = dict(head=git("rev-parse", "HEAD"), tree=git("rev-parse", "HEAD^{tree}"),
                python=sys.version, torch=torch.__version__, cpu=platform.processor(),
                weights=weights, rows=rows, replay=traces)
    raw = json.dumps(data, allow_nan=False, indent=2).encode()
    (folder / "integration.json").write_bytes(raw)
    print(hashlib.sha256(raw).hexdigest())
    print(summary(rows, traces))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
