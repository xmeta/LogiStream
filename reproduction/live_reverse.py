"""Paired replay of topology-only and record-based reverse indexes."""
import argparse
import json
from itertools import permutations
from time import perf_counter_ns

from logistream.experiments.live_reverse import LiveAudit
from logistream.experiments.packed_reverse import ReverseAudit
from reproduction.target_sleep import BUDGET, cases, load, pato

MODES = ("keep", "recycle", "live")


def run(mode, initial, base, groups):
    audit = LiveAudit(BUDGET) if mode == "live" else ReverseAudit(BUDGET, recycle=mode == "recycle")
    if not audit.advance(bytes(32), initial, base):
        raise ValueError("initial replay")
    update = verify = 0
    for records, tip, claims in groups:
        start = perf_counter_ns()
        if not audit.advance(base, records, tip):
            raise ValueError("advance")
        middle = perf_counter_ns()
        if not audit.verify(tip, claims):
            raise ValueError("audit")
        end = perf_counter_ns()
        update += middle - start
        verify += end - middle
        base = tip
    ref = audit._reference
    if ref.payload_peak > BUDGET or ref.used + ref.mask_bytes > BUDGET:
        raise ValueError("payload overflow")
    stats = {k: getattr(ref, k) for k in (
        "scans", "reuses", "releases", "builds", "hits", "index_peak", "payload_peak")}
    return [update, verify], stats


def compare(args, timing):
    kind, initial, base, groups = args
    samples = {k: [] for k in MODES}
    stats = {}
    for order in permutations(MODES) if timing else [MODES]:
        for mode in order:
            elapsed, counts = run(mode, initial, base, groups)
            if stats.setdefault(mode, counts) != counts:
                raise ValueError("unstable counts")
            samples[mode].append(elapsed)
    result = dict(kind=kind, budget=BUDGET, questions=sum(len(q) for _, _, q in groups), stats=stats)
    if timing:
        result["times_ns"] = samples
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--counts", action="store_true")
    options = parser.parse_args()
    for name, loader in (("ENVO", load), ("PATO", pato)):
        before, after = list(loader())[-2:]
        for seed in range(814, 818 if options.counts else 815):
            for args in cases(before, after, seed):
                print(json.dumps(dict(graph=name, seed=seed, **compare(args, not options.counts))), flush=True)
