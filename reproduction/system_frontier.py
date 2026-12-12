"""Budget replay for the fixed parent schema. See docs/system-frontier.md."""
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
import subprocess
import sys
from time import perf_counter_ns
import tracemalloc

import numpy as np

from logistream.core.ledger import DOMAIN, PREPARED, Record, parse, solve
from logistream.core.witness import WitnessSession, solve_witness
from logistream.experiments.integration import neural_rank, reconstruct
from reproduction.learning_pilot import git
from reproduction.witness_study import oracle

ROUTES = ("scan", "witness", "reuse", "transformer", "gated", "compact")
LOADS = ("single", "repeat", "vary", "revoke")
SEEDS = range(11, 16)


def design(followup):
    return (("witness", "reuse"), range(21, 26)) if followup else (ROUTES, SEEDS)


def scenario(seed, case, load):
    rng = random.Random(440000 + 100 * seed + case)
    people = rng.sample(DOMAIN, 8)
    n = 1 + case % 7
    edges = list(zip(people[:n], people[1:n+1]))
    if n < 7:
        edges.append((people[0], people[-1]))
    records = []
    for a, b in edges:
        raw = f"parent({a},{b})"
        records.append(Record(raw, "generated", len(records)))
        records.append(Record(raw, "trusted", len(records), "ADMIT", len(records)))
    for _ in range(case % 5):
        a, b = rng.sample(people, 2)
        records.append(Record(f"parent({a},{b})", "noise", len(records), "HYPOTHESIS"))
    index = 2 * rng.randrange(n)
    change = Record(records[index].raw, "trusted", len(records), "RETRACT", index + 1)
    queries = [f"ancestor({a},{people[n]})" for a in people]
    if load != "vary":
        queries = queries[:1] * (1 if load == "single" else 8)
    batches = [(records, queries)]
    if load == "revoke":
        batches = [(records, queries[:4]), (records + [change], queries[4:])]
    expected = [bool(oracle(history, text)) for history, texts in batches for text in texts]
    raw = json.dumps([([asdict(r) for r in history], texts) for history, texts in batches],
                     separators=(",", ":")).encode()
    return raw, expected


def execute(route, model, raw):
    session = WitnessSession() if route == "reuse" else None
    outputs = []
    for history, texts in json.loads(raw):
        snap, tip = reconstruct([Record(**row) for row in history])
        for text in texts:
            if session:
                answer = session.query(snap, tip, text)
            elif route == "witness":
                answer = solve_witness(snap, tip, text)
            else:
                rank = neural_rank(model, snap, parse(text, "ancestor")) if model is not None else None
                answer = solve(snap, tip, text, rank)
            outputs.append((answer.status, answer.recheck(snap, tip, text), len(answer.proof)))
    return outputs, session.hits if session else 0


def prepare(route, seed):
    if route in ROUTES[:3]:
        return None, dict(retained=0, build_ns=0)
    import torch
    from logistream.experiments.compact import CompactRecall
    from logistream.experiments.learning import train
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    kind = "role" if route == "compact" else route
    start = perf_counter_ns()
    model, stats = train(kind, seed, False)
    if route == "compact":
        model = CompactRecall(model)
    elapsed = perf_counter_ns() - start
    expected = [row["weights"] for row in map(json.loads, Path(f"results/pilot-v1/{kind}.jsonl").read_bytes().splitlines())
                if row["seed"] == seed and not row["lm"]]
    if expected != [stats["weights"]]:
        raise ValueError("unmatched model")
    size = sum(x.numel() * x.element_size() for x in (*model.parameters(), *model.buffers()))
    return model, dict(retained=size, build_ns=elapsed, weights=stats["weights"], torch=torch.__version__)


def worker(route, followup):
    import psutil
    proc = psutil.Process()
    for seed in design(followup)[1]:
        model, setup = prepare(route, seed)
        rows = []
        for case in range(20):
            for load in LOADS:
                raw, expected = scenario(seed, case, load)
                start = perf_counter_ns()
                outputs, hits = execute(route, model, raw)
                elapsed = perf_counter_ns() - start
                tracemalloc.start()
                again = execute(route, model, raw)
                peak = tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
                if (outputs, hits) != again:
                    raise ValueError("inconsistent memory replay")
                mem = proc.memory_info()
                rows.append(dict(case=case, load=load, data=sha256(raw).hexdigest(), size=len(raw),
                                 expected=expected, outputs=outputs, hits=hits, ns=elapsed, heap=peak,
                                 rss=mem.rss, peak=getattr(mem, "peak_wset", None)))
        print(json.dumps(dict(seed=seed, route=route, setup=setup, rows=rows)), flush=True)
        del model


def summary(runs, followup=False):
    routes, seeds = design(followup)
    panel = {(r["route"], r["seed"], row["case"], row["load"]): (r["setup"], row)
             for r in runs for row in r["rows"]}
    if (len(panel) != 400 * len(routes) or len(runs) != 5 * len(routes)
            or any(len(r["rows"]) != 80 for r in runs)):
        raise ValueError("incomplete grid")
    for seed in seeds:
        for case in range(20):
            for load in LOADS:
                raw, expected = scenario(seed, case, load)
                baseline = panel[routes[0], seed, case, load][1]
                if baseline["data"] != sha256(raw).hexdigest() or baseline["expected"] != expected:
                    raise ValueError("scenario mismatch")
    report = {}
    for load in LOADS:
        stats, medians = {}, {}
        for route in routes:
            times, memory, medians[route] = [], [], []
            total = correct = false_accept = within_time = within_space = 0
            for seed in seeds:
                sample = []
                for case in range(20):
                    setup, row = panel[route, seed, case, load]
                    base = panel[routes[0], seed, case, load][1]
                    if (row["data"] != base["data"] or row["expected"] != base["expected"]
                            or len(row["outputs"]) != (1 if load == "single" else 8)
                            or any(type(v) is not int or v <= 0 for v in (row["ns"], row["heap"], row["rss"]))
                            or type(setup["retained"]) is not int or setup["retained"] < 0
                            or (row["peak"] is not None and
                                (type(row["peak"]) is not int or row["peak"] < row["rss"]))):
                        raise ValueError("invalid batch")
                    count = 0
                    for (status, checked, nodes), positive in zip(row["outputs"], row["expected"], strict=True):
                        if (type(checked) is not bool or type(positive) is not bool
                                or status not in ("VERIFIED", "NONDERIVED", "UNKNOWN")
                                or type(nodes) is not int or not 0 <= nodes <= 128
                                or (status != "VERIFIED" and (nodes or checked))):
                            raise ValueError("invalid outcome")
                        if status == "VERIFIED" and (not checked or not positive or nodes <= 0):
                            false_accept += 1
                        if positive:
                            count += int(status == "VERIFIED" and checked and nodes > 0)
                        else:
                            count += int(status == "NONDERIVED" and not checked)
                    total += len(row["outputs"])
                    correct += count
                    sample.append(row["ns"] / 1e6)
                    memory.append(row["heap"] + setup["retained"])
                    if row["ns"] <= len(row["outputs"]) * 1000000:
                        within_time += count
                    if memory[-1] <= 131072 and row["peak"] is not None and row["peak"] <= 2**30:
                        within_space += count
                times.extend(sample)
                medians[route].append(float(np.median(sample)))
            stats[route] = dict(n=total, correct=correct, false_accept=false_accept,
                                time_correct=within_time, memory_correct=within_space,
                                p50=float(np.median(times)), p95=float(np.percentile(times, 95)),
                                bytes=max(memory))
        eligible = {k: (v["p50"], v["bytes"]) for k, v in stats.items()
                    if v["n"] == v["correct"] and not v["false_accept"]}
        frontier = [k for k, a in eligible.items() if not any(
            b != a and b[0] <= a[0] and b[1] <= a[1] for b in eligible.values())]
        ratios = np.divide(medians["reuse"], medians["witness"])
        boot = np.random.default_rng(4401).choice(ratios, (10000, 5)).mean(1)
        report[load] = dict(routes=stats, frontier=frontier, ratio=float(ratios.mean()),
                            interval=np.percentile(boot, [2.5, 97.5]).tolist())
    return report


def run(folder, followup):
    if git("status", "--porcelain"):
        raise ValueError("clean checkout required")
    folder.mkdir(parents=True, exist_ok=False)
    meta = dict(head=git("rev-parse", "HEAD"), python=sys.version, cpu=platform.processor(), followup=followup,
                rules_suffix=len(PREPARED.suffix), status="started")
    manifest = folder / "manifest.json"
    runs = []
    try:
        for route in design(followup)[0]:
            path = folder / (route + ".jsonl")
            with path.open("w") as out:
                subprocess.run([sys.executable, "-m", "reproduction.system_frontier", "--worker", route,
                                "followup" if followup else "original"],
                               stdout=out, check=True, timeout=900)
            meta[route] = sha256(path.read_bytes()).hexdigest()
            runs.extend(map(json.loads, path.read_bytes().splitlines()))
            print(route, "finished", flush=True)
        if git("rev-parse", "HEAD") != meta["head"] or git("diff", "--name-only", "HEAD"):
            raise RuntimeError("checkout changed during measurement")
        meta.update(status="complete", summary=summary(runs, followup))
    except BaseException as exc:
        meta.update(status="failed", reason=str(exc))
        raise
    finally:
        manifest.write_text(json.dumps(meta, indent=2))


def audit(folder):
    meta = json.loads((folder / "manifest.json").read_bytes())
    if meta["status"] != "complete":
        raise ValueError("unfinished run")
    runs = []
    followup = meta.get("followup", False)
    for route in design(followup)[0]:
        data = (folder / (route + ".jsonl")).read_bytes()
        if sha256(data).hexdigest() != meta[route]:
            raise ValueError("worker digest mismatch")
        workers = list(map(json.loads, data.splitlines()))
        if any(r["route"] != route for r in workers):
            raise ValueError("worker mislabelled")
        runs.extend(workers)
    result = summary(runs, followup)
    if result != meta["summary"]:
        raise ValueError("aggregate mismatch")
    return result


if __name__ == "__main__":
    if sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3] == "followup")
    elif sys.argv[1] == "--audit":
        print(json.dumps(audit(Path(sys.argv[2])), indent=2))
    else:
        run(Path(sys.argv[1]), "--followup" in sys.argv[2:])
