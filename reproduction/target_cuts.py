"""Target locality controls on the pinned development release pairs."""
import json
from itertools import permutations
from random import Random
from time import perf_counter_ns

from logistream.experiments.target_cuts import TargetAudit
from logistream.experiments.two_hop_gate import TwoHopAudit
from reproduction.folding_masks import BUDGET
from reproduction.reachability_masks import closure, inputs, load, pato, prepare_claims, stream

MODES = ("hop", "frequency", "miss")
KINDS = ("fixed", "moving", "step", "prior")


def workload(before, after, kind, seed):
    if kind in ("step", "prior"):
        return inputs(before, after, kind, seed)
    initial, batches = stream(before, after, seed)
    pool = sorted({y for _, y in closure(before[1]) - before[1]})
    rng = Random(seed)
    for i, (_, _, qs) in enumerate(batches):
        if not i or (kind == "moving" and i % 32 == 0):
            targets = rng.sample(pool, 4)
        qs[1:] = [(x, rng.choice(targets)) for x, _ in qs[1:]]
    return prepare_claims(initial, batches)


def run(initial, base, groups, mode):
    audit = TwoHopAudit(BUDGET) if mode == "hop" else TargetAudit(BUDGET, mode)
    if not audit.advance(bytes(32), initial, base):
        raise ValueError("invalid initial replay")
    start = perf_counter_ns()
    for records, tip, claims in groups:
        if not audit.advance(base, records, tip) or not audit.verify(tip, claims):
            raise ValueError("audit mismatch")
        base = tip
    elapsed = perf_counter_ns() - start
    rows = audit._reference
    if rows.payload_peak > BUDGET:
        raise ValueError("payload overflow")
    return elapsed, {k: getattr(rows, k, 0) for k in (
        "builds", "hits", "scans", "invalidated", "peak_cut_bytes", "payload_peak")}


def compare(before, after, kind, seed):
    args = workload(before, after, kind, seed)
    stats = {}
    samples = {k: [] for k in MODES}
    for order in permutations(MODES):
        for mode in order:
            elapsed, counts = run(*args, mode)
            if stats.setdefault(mode, counts) != counts:
                raise ValueError("inconsistent counts")
            samples[mode].append(elapsed)
    return dict(kind=kind, seed=seed, budget=BUDGET, stats=stats, times_ns=samples,
                questions=sum(len(qs) for _, _, qs in args[2]),
                positive=sum(bool(a.path) for _, _, qs in args[2] for _, a in qs))


if __name__ == "__main__":
    for graph, loader in (("ENVO", load), ("PATO", pato)):
        before, after = list(loader())[-2:]
        for kind in KINDS:
            print(json.dumps(dict(graph=graph, **compare(before, after, kind, 801))), flush=True)
