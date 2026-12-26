"""Compare full replay, incremental flush and incremental dependency checks."""
import json
from random import Random
from statistics import median
from time import perf_counter_ns

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.release_delta import load, pato, stream, oracle
from reproduction.revision_forest import score


def workload(before, after, fixed, seed):
    initial, batches = stream(before, after, seed)
    rng = Random(seed)
    nodes = sorted(set(before[0]) | set(after[0]))
    roots = rng.sample(nodes, 31)
    # Fixed and moving roots use identical targets and the same revision stream.
    items = []
    for s, f, qs in batches[:16]:
        queries = [qs[0]] + [(roots[i] if fixed else x, y)
                             for i, (x, y) in enumerate(qs[1:])]
        items.append((s, f, queries))
    m = RowFirst()
    for slot, fact in enumerate(initial):
        m.update(slot, fact)
    stages = []
    start = 0
    for (s, f, queries), (slots, labels) in zip(items, oracle(initial, items), strict=True):
        m.update(s, f)
        claims = [(q, m.ask(*q)) for q in queries]
        for (q, a), label in zip(claims, labels, strict=True):
            score(slots, q, a, label)
        stages.append((start, len(m.history), m.tip, claims))
        start = len(m.history)
    return m.history, stages


def run(mode, history, stages):
    audit = IncrementalAudit(retain=mode == "fifo") if mode != "full" else None
    base = bytes(32)
    for start, end, tip, claims in stages:
        if audit is None:
            ok = verify_batch(history[:end], tip, claims)
        else:
            ok = audit.advance(base, history[start:end], tip) and audit.verify(tip, claims)
        if not ok:
            raise ValueError("valid claim rejected")
        base = tip
    return audit.counts if audit else None


def compare(history, stages):
    modes = ["full", "flush", "fifo"]
    times = {mode: [] for mode in modes}
    counts = {}
    for i in range(3):
        for mode in modes[i:] + modes[:i]:
            start = perf_counter_ns()
            counts[mode] = run(mode, history, stages)
            times[mode].append(perf_counter_ns() - start)
    return dict(versions=len(stages), claims=sum(len(s[-1]) for s in stages),
                counts=counts, times_ns=times,
                median_ms={mode: median(t)/1e6 for mode, t in times.items()})


if __name__ == "__main__":
    for name, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for fixed in (False, True):
            history, stages = workload(before, after, fixed, 811)
            for case, selected in (("first", stages[:1]), ("stream", stages)):
                print(json.dumps(dict(graph=name, fixed=fixed, case=case, seed=811,
                                      **compare(history, selected))), flush=True)
