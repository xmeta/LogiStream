"""Compare rebuilding, immediate retention and second-use retention."""
import argparse
import json
from itertools import permutations
from time import perf_counter_ns, process_time_ns

from logistream.experiments.packed_reverse import ReverseAudit
from logistream.experiments.target_sleep import SleepAudit
from reproduction.target_sleep import cases, load, pato, BUDGET

MODES = ("short", "keep", "second")


def run(mode, initial, base, groups):
    audit = (SleepAudit(BUDGET, sleep=False) if mode == "short"
             else ReverseAudit(BUDGET, delay=mode == "second", recycle=mode == "recycle"))
    if not audit.advance(bytes(32), initial, base):
        raise ValueError("invalid initial replay")
    start = perf_counter_ns()
    cpu = process_time_ns()
    for records, tip, claims in groups:
        if not audit.advance(base, records, tip) or not audit.verify(tip, claims):
            raise ValueError("audit mismatch")
        base = tip
    cost = process_time_ns() - cpu
    wall = perf_counter_ns() - start
    ref = audit._reference
    if ref.payload_peak > BUDGET or ref.used + ref.mask_bytes > BUDGET:
        raise ValueError("payload overflow")
    return [wall, cost], {k: getattr(ref, k, 0) for k in (
        "scans", "reuses", "releases", "builds", "hits", "index_peak", "payload_peak")}


def compare(args, seed, timing):
    kind, initial, base, groups = args
    stats, samples = {}, {k: [] for k in MODES}
    for order in permutations(MODES) if timing else [MODES]:
        for k in order:
            elapsed, counts = run(k, initial, base, groups)
            if stats.setdefault(k, counts) != counts:
                raise ValueError("unstable counts")
            samples[k].append(elapsed)
    result = dict(kind=kind, seed=seed, budget=BUDGET, stats=stats,
                  questions=sum(len(qs) for _, _, qs in groups))
    if timing:
        result["times_ns"] = samples
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--counts", action="store_true")
    options = parser.parse_args()
    for graph, loader in (("ENVO", load), ("PATO", pato)):
        before, after = list(loader())[-2:]
        for seed in range(810, 814 if options.counts else 811):
            for args in cases(before, after, seed):
                print(json.dumps(dict(graph=graph, **compare(args, seed, not options.counts))), flush=True)
