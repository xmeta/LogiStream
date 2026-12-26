"""Equal retained payload across policies on causally interleaved query workloads."""
import json
import platform
from time import perf_counter_ns

from logistream.experiments.folding_masks import FoldingAudit, POLICIES
from reproduction.reachability_masks import inputs, load, pato

BUDGET = 128 * 1024
SEED = 768


def workloads(before, after, seed=SEED):
    initial, base, step = inputs(before, after, "step", seed)
    other, tip, prior = inputs(before, after, "prior", seed)
    if initial != other or base != tip or len(step) != len(prior):
        raise ValueError("not the same initial stream")
    for a, b in zip(step, prior, strict=True):
        if a[:2] != b[:2]:
            raise ValueError("unaligned edits")
    yield "step", initial, base, step
    yield "prior", initial, base, prior
    for name, length in (("thirds", (len(step) + 2) // 3), ("burst", 16)):
        groups = [prior[i] if (i // length) % 2 else step[i] for i in range(len(step))]
        yield name, initial, base, groups


def run(initial, base, groups, policy):
    audit = FoldingAudit(BUDGET, policy)
    if not audit.advance(bytes(32), initial, base):
        raise ValueError("invalid initial replay")
    start = perf_counter_ns()
    for edits, tip, claims in groups:
        if not audit.advance(base, edits, tip) or not audit.verify(tip, claims):
            raise ValueError("invalid advance or evidence")
        base = tip
    elapsed = perf_counter_ns() - start
    rows = audit._reference
    if rows.payload_peak > BUDGET or rows.used + rows.mask_bytes > BUDGET:
        raise ValueError("retained payload overflow")
    counts = {k: getattr(rows, k) for k in ("builds", "work", "excluded", "compilations",
                                          "folds", "resumes", "drops", "payload_peak", "mask_bytes")}
    return elapsed, counts


def compare(kind, initial, base, groups):
    times = {k: [] for k in POLICIES}
    stats = {}
    for reverse in (False, True):
        for shift in range(len(POLICIES)):
            order = POLICIES[shift:] + POLICIES[:shift]
            for k in reversed(order) if reverse else order:
                elapsed, counts = run(initial, base, groups, k)
                if stats.setdefault(k, counts) != counts:
                    raise ValueError("inconsistent counts")
                times[k].append(elapsed)
    return dict(kind=kind, seed=SEED, budget=BUDGET, python=platform.python_version(),
                changes=len(groups), questions=sum(len(qs) for _, _, qs in groups),
                positive=sum(bool(a.path) for _, _, qs in groups for _, a in qs),
                stats=stats, times_ns=times)


if __name__ == "__main__":
    for name, loader in (("ENVO", load), ("PATO", pato)):
        for args in workloads(*list(loader())[-2:]):
            print(json.dumps(dict(graph=name, **compare(*args))), flush=True)
