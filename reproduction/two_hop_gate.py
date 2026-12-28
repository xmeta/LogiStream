"""Paired follow-up with new generated questions on the same release pairs."""
import json
import platform
import argparse
from itertools import permutations
from time import perf_counter_ns

from logistream.experiments.folding_masks import FoldingAudit
from logistream.experiments.two_hop_gate import TwoHopAudit
from reproduction.folding_masks import BUDGET, workloads
from reproduction.reachability_masks import load, pato

SEED = 769
MODES = ("rows", "fold", "hop")


def measure(initial, base, groups, mode):
    start = perf_counter_ns()
    audit = TwoHopAudit(BUDGET) if mode == "hop" else FoldingAudit(BUDGET, mode)
    if not audit.advance(bytes(32), initial, base):
        raise ValueError("invalid base")
    ready = perf_counter_ns()
    for records, tip, claims in groups:
        if not audit.advance(base, records, tip) or not audit.verify(tip, claims):
            raise ValueError("audit mismatch")
        base = tip
    end = perf_counter_ns()
    rows = audit._reference
    if rows.payload_peak > BUDGET or rows.used + rows.mask_bytes > BUDGET:
        raise ValueError("payload overflow")
    counts = dict(builds=rows.builds, excluded=rows.excluded, peak=rows.payload_peak,
                  adjustments=getattr(rows, "adjustments", 0), mask_bytes=rows.mask_bytes)
    return (ready - start, end - ready), counts


def compare(kind, initial, base, groups):
    samples = {k: [] for k in MODES}
    stats = {}
    for order in permutations(MODES):
        for k in order:
            elapsed, counts = measure(initial, base, groups, k)
            if stats.setdefault(k, counts) != counts:
                raise ValueError("inconsistent counts")
            samples[k].append(elapsed)
    return dict(kind=kind, seed=SEED, python=platform.python_version(), budget=BUDGET,
                questions=sum(len(qs) for _, _, qs in groups),
                positive=sum(bool(a.path) for _, _, qs in groups for _, a in qs),
                times_ns=samples, stats=stats)


def sensitivity(graph, before, after):
    """Compare deterministic counts, keeping the release pairs and budget fixed."""
    for seed in range(770, 774):
        for kind, initial, base, groups in workloads(before, after, seed):
            stats = {k: measure(initial, base, groups, k)[1] for k in ("rows", "hop")}
            yield dict(graph=graph, kind=kind, seed=seed, budget=BUDGET,
                       questions=sum(len(qs) for _, _, qs in groups), stats=stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sensitivity", action="store_true")
    options = parser.parse_args()
    for name, loader in (("ENVO", load), ("PATO", pato)):
        before, after = list(loader())[-2:]
        if options.sensitivity:
            for row in sensitivity(name, before, after):
                print(json.dumps(row), flush=True)
        else:
            for args in workloads(before, after, seed=SEED):
                print(json.dumps(dict(graph=name, **compare(*args))), flush=True)
