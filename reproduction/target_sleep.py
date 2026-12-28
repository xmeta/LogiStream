"""Paired tests of short windows and build-triggered wakeups."""
import argparse
import json
from pathlib import Path
from time import perf_counter_ns

from logistream.experiments.target_sleep import SleepAudit, WatchAudit
from logistream.experiments.target_cuts import TargetAudit
from logistream.experiments.two_hop_gate import TwoHopAudit
from reproduction.target_cuts import BUDGET, load, pato, workload

MODES = ("hop", "miss", "short", "sleep")
PHASE = 32
SEED = 805


def cases(before, after, seed):
    initial, base, moving = workload(before, after, "moving", seed)
    yield "moving", initial, base, moving
    for kind in ("step", "prior"):
        start, tip, other = workload(before, after, kind, seed)
        if start != initial or tip != base:
            raise ValueError("initial ledger mismatch")
        mixed = []
        for i, (a, b) in enumerate(zip(moving, other, strict=True)):
            if a[:2] != b[:2]:
                raise ValueError("edit mismatch")
            mixed.append(a if i // PHASE % 2 else b)
        yield kind, start, tip, other
        yield kind + "-switch", start, tip, mixed


def run(mode, initial, base, groups, *, trace=False):
    if mode == "hop":
        audit = TwoHopAudit(BUDGET)
    elif mode in ("watch", "recent"):
        audit = WatchAudit(BUDGET, recent=mode == "recent")
    elif mode == "miss":
        audit = TargetAudit(BUDGET, "miss")
    else:
        audit = SleepAudit(BUDGET, sleep=mode == "sleep")
    if not audit.advance(bytes(32), initial, base):
        raise ValueError("initial replay")
    ref = audit._reference
    hits = []
    start = perf_counter_ns()
    for edits, tip, claims in groups:
        if not audit.advance(base, edits, tip) or not audit.verify(tip, claims):
            raise ValueError("evidence mismatch")
        if trace:
            hits.append(getattr(ref, "hits", 0))
        base = tip
    elapsed = perf_counter_ns() - start
    if ref.payload_peak > BUDGET:
        raise ValueError("payload exceeded")
    counts = {k: getattr(ref, k, 0) for k in
              ("builds", "hits", "scans", "sleeps", "wakes", "payload_peak")}
    if mode in ("watch", "recent"):
        counts.update(early=ref.early, sampled=ref.sampled)
    return elapsed, counts, hits


def delays(hits):
    """One-based batch of first exclusion in each complete concentrated phase."""
    result = []
    for lo in range(PHASE, len(hits) - PHASE + 1, 2 * PHASE):
        result.append(next((j + 1 for j in range(PHASE)
                            if hits[lo+j] > hits[lo-1]), None))
    return result


def compare(args, seed, timing):
    kind, initial, base, groups = args
    stats, latency = {}, {}
    for mode in MODES:
        _, stats[mode], hits = run(mode, initial, base, groups, trace=True)
        if kind.endswith("-switch") and mode != "hop":
            latency[mode] = delays(hits)
    row = dict(kind=kind, seed=seed, budget=BUDGET, stats=stats, first_hit=latency,
               questions=sum(len(qs) for _, _, qs in groups))
    if timing:
        times = {k: [] for k in MODES}
        for reverse in (False, True):
            for i in range(len(MODES)):
                order = MODES[i:] + MODES[:i]
                for k in reversed(order) if reverse else order:
                    elapsed, counts, _ = run(k, initial, base, groups)
                    if counts != stats[k]:
                        raise ValueError("unstable counts")
                    times[k].append(elapsed)
        row["times_ns"] = times
    return row


def results(seed, timing):
    for name, loader in (("ENVO", load), ("PATO", pato)):
        for args in cases(*list(loader())[-2:], seed):
            yield dict(graph=name, **compare(args, seed, timing))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--seeds", action="store_true")
    options = parser.parse_args()
    if options.check:
        path = Path(__file__).resolve().parents[1] / "results/target-sleep-dev.jsonl"
        for expected, actual in zip(map(json.loads, path.read_text().splitlines()),
                                    results(SEED, False), strict=True):
            del expected["times_ns"]
            if expected != actual:
                raise ValueError("saved result mismatch")
        print("counts and first-hit batches match")
    else:
        for seed in (range(806, 809) if options.seeds else (SEED,)):
            for row in results(seed, not options.seeds):
                print(json.dumps(row), flush=True)
