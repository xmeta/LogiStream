"""Paired development benchmark of causal cache policies on late release deltas."""
import json
from random import Random
from statistics import median
from time import perf_counter_ns

from logistream.experiments.adaptive_audit import AdaptiveAudit, GraceAudit
from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.retention_control import ControlledAudit, ControlledRows
from reproduction.release_delta import load, pato, stream, oracle
from reproduction.revision_forest import score


class AlwaysThree(ControlledRows):
    """Same cache, eviction and validation rules with no prediction."""

    def _choose(self):
        return 3


def three():
    audit = ControlledAudit()
    audit._reference = AlwaysThree()
    return audit


FACTORIES = {"flush": IncrementalAudit, "fifo": lambda: IncrementalAudit(retain=True),
             "demand": AdaptiveAudit, "grace": GraceAudit, "three": three,
             "auto": ControlledAudit}
KINDS = ("moving", "fixed", "two", "three", "mixed")


def stage_inputs(before, after, seed, kind):
    initial, batches = stream(before, after, seed)
    rng = Random(seed)
    pool = rng.sample(sorted(set(before[0]) | set(after[0])), 93)
    # Apply the earlier changes without querying. Include only the last 48
    # revisions in the experiment, keeping original slot and record numbers.
    if len(batches) < 48:
        raise ValueError("need 48 changes")
    m = RowFirst()
    for slot, fact in enumerate(initial):
        m.update(slot, fact)
    for slot, fact, _ in batches[:-48]:
        m.update(slot, fact)
    stages = []
    start = 0
    for i, (slot, fact, qs) in enumerate(batches[-48:]):
        m.update(slot, fact)
        period = (0, 1, 2, 3, 0, 1)[i//8] if kind == "mixed" else KINDS.index(kind)
        if period:
            offset = 31 * (i % period)
            qs = [qs[0]] + [(pool[offset + j], y) for j, (_, y) in enumerate(qs[1:])]
        claims = [(q, m.ask(*q)) for q in qs]
        stages.append((start, len(m.history), m.tip, claims))
        start = len(m.history)
    # Independent reachability oracle with the original record numbering.
    items = [(s, f, []) for s, f, _ in batches[:-48]]
    items.extend((s, f, [q for q, _ in stage[3]])
                 for (s, f, _), stage in zip(batches[-48:], stages, strict=True))
    for (_, _, qs), (slots, labels), (_, _, _, claims) in zip(
            items[-48:], list_of_last_labels(initial, items), stages, strict=True):
        for (q, answer), label in zip(claims, labels, strict=True):
            score(slots, q, answer, label)
    return m.history, stages


def list_of_last_labels(initial, items):
    for i, result in enumerate(oracle(initial, items)):
        if i >= len(items) - 48:
            yield result


def run(factory, history, stages, trace=False):
    start = perf_counter_ns()
    audit = factory()
    _, end, base, first = stages[0]
    if not audit.advance(bytes(32), history[:end], base) or not audit.verify(base, first):
        raise ValueError("initial verification failed")
    choices = []
    warm = perf_counter_ns()
    for lo, hi, tip, claims in stages[1:]:
        if not audit.advance(base, history[lo:hi], tip) or not audit.verify(tip, claims):
            raise ValueError("verification failed")
        if trace:
            choices.append(audit.horizon)
        base = tip
    end = perf_counter_ns()
    return [end-warm, end-start], audit.counts, choices


def compare(history, stages, seed):
    times = {name: [] for name in FACTORIES}
    counts = {}
    order = list(FACTORIES)
    for rep in range(len(order)):
        shift = (seed+rep) % len(order)
        for name in order[shift:] + order[:shift]:
            elapsed, count, _ = run(FACTORIES[name], history, stages)
            if counts.setdefault(name, count) != count:
                raise ValueError("non-reproducible counts")
            times[name].append(elapsed)
    _, _, choices = run(ControlledAudit, history, stages, trace=True)
    return dict(times_ns=times, counts=counts, choices=choices)


def summarize(rows):
    for graph in ("envo", "pato"):
        for kind in KINDS:
            group = [r for r in rows if r["graph"] == graph and r["kind"] == kind]
            if sorted(r["seed"] for r in group) != list(range(841, 845)):
                raise ValueError("incomplete cell")
            ratios = []
            for column in (0, 1):
                values = [{k: median(t[column] for t in r["times_ns"][k])
                           for k in FACTORIES} for r in group]
                ratios.append({k: round(median(v[k]/v["flush"] for v in values), 3)
                               for k in FACTORIES})
            yield graph, kind, ratios


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--summary"]:
        for row in summarize([json.loads(line) for line in sys.stdin]):
            print(json.dumps(row))
    else:
        for graph, loader in (("envo", load), ("pato", pato)):
            before, after = list(loader())[-2:]
            for seed in range(841, 845):
                for kind in KINDS:
                    history, stages = stage_inputs(before, after, seed, kind)
                    print(json.dumps(dict(graph=graph, seed=seed, kind=kind,
                                          **compare(history, stages, seed))), flush=True)
