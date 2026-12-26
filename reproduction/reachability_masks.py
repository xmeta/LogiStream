"""Development replay of two public release pairs, with generated queries."""
import json
import platform
from random import Random
from sys import getsizeof
from time import perf_counter_ns, process_time_ns

from logistream.experiments.reachability_masks import MaskAudit
from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.envo_revisions import closure
from reproduction.release_delta import load, pato, stream, oracle
from reproduction.revision_forest import score

MODES = ("gate", "wide", "once", "paired", "demand", "adaptive")
BUDGET = 32768


def inputs(before, after, kind, seed=523):
    initial, batches = stream(before, after, seed)
    if kind == "bulk":
        queries = [q for _, _, qs in batches for q in qs]
        batches = [(slot, fact, []) for slot, fact, _ in batches]
        batches[-1][2].extend(queries)
    elif kind == "hot":
        # Same 31 roots throughout, alongside the endpoint of the edited edge.
        roots = Random(seed).sample(before[0], 31)
        for _, _, qs in batches:
            qs[1:] = [(x, y) for x, (_, y) in zip(roots, qs[1:], strict=True)]
    elif kind == "prior":
        # Stress the negative filter with old positive, non-direct queries.
        prior = sorted(closure(before[1]) - before[1])
        rng = Random(seed)
        for _, _, qs in batches:
            qs[1:] = rng.choices(prior, k=31)
    elif kind != "step":
        raise ValueError("unknown workload")

    return prepare_claims(initial, batches)


def prepare_claims(initial, batches):
    writer = RowFirst()
    for slot, fact in enumerate(initial):
        writer.update(slot, fact)
    base = writer.tip
    groups = []
    pending = len(initial)
    for (slot, fact, qs), (active, labels) in zip(batches, oracle(initial, batches), strict=True):
        writer.update(slot, fact)
        if not qs:
            continue
        claims = []
        for q, label in zip(qs, labels, strict=True):
            a = writer.ask(*q)
            score(active, q, a, label)
            claims.append((q, a))
        groups.append((writer.history[pending:], writer.tip, claims))
        pending = len(writer.history)
    return writer.history[:len(initial)], base, groups


def replay(initial, base, groups, mode):
    start = perf_counter_ns()
    if mode == "wide":
        audit = MaskAudit(512 * 1024, "gate")
        audit._reference.LIMIT = 4096
    else:
        audit = MaskAudit(BUDGET, mode)
    if not audit.advance(bytes(32), initial, base):
        raise ValueError("initial replay")
    setup = perf_counter_ns() - start
    start = perf_counter_ns()
    cpu_start = process_time_ns()
    for records, tip, claims in groups:
        if not audit.advance(base, records, tip) or not audit.verify(tip, claims):
            raise ValueError("audit mismatch")
        base = tip
    cpu = process_time_ns() - cpu_start
    elapsed = perf_counter_ns() - start
    ref = audit._reference
    masks = ref.masks
    # Retained map and values, excluding borrowed vertex keys and temporary reverse edges.
    size = 0 if masks is None else getsizeof(masks) + sum(map(getsizeof, masks.values()))
    if ref.peak > ref.budget:
        raise ValueError("row budget exceeded")
    return setup, elapsed, cpu, dict(builds=ref.builds, visits=ref.work, excluded=ref.excluded,
                                     compiled=ref.compilations, spill_misses=ref.spill_misses,
                                     row_peak=ref.peak, mask_bytes=size)


def compare(before, after, kind):
    initial, base, groups = inputs(before, after, kind)
    stats = {}
    times = {k: [] for k in MODES}
    for reverse in (False, True):
        for i in range(len(MODES)):
            order = MODES[i:] + MODES[:i]
            for k in reversed(order) if reverse else order:
                setup, elapsed, cpu, counts = replay(initial, base, groups, k)
                if stats.setdefault(k, counts) != counts:
                    raise ValueError("unstable replay")
                times[k].append((setup, elapsed, cpu))
    return dict(kind=kind, python=platform.python_version(), budget=BUDGET, wide_budget=512 * 1024,
                changes=sum(len(records) for records, _, _ in groups),
                questions=sum(len(qs) for _, _, qs in groups),
                positive=sum(bool(a.path) for _, _, qs in groups for _, a in qs),
                stats=stats, times_ns=times)


if __name__ == "__main__":
    for name, loader in (("ENVO", load), ("PATO", pato)):
        before, after = list(loader())[-2:]
        for kind in ("bulk", "step", "hot", "prior"):
            print(json.dumps(dict(graph=name, **compare(before, after, kind))), flush=True)
