"""Isolate verification after a first successful batch, including suffix updates."""
import json
from statistics import median
from time import perf_counter_ns

from logistream.experiments.incremental_audit import IncrementalAudit
from reproduction.incremental_audit import load, pato, workload


def warm(history, stages):
    _, end, tip, claims = stages[0]
    times = {"flush": [], "fifo": []}
    counts = {}
    for i in range(6):
        for mode in list(times)[::1 if i % 2 else -1]:
            audit = IncrementalAudit(retain=mode == "fifo")
            if not audit.advance(bytes(32), history[:end], tip) or not audit.verify(tip, claims):
                raise ValueError("initialization failed")
            base = tip
            start = perf_counter_ns()
            for lo, hi, current, batch in stages[1:]:
                if not audit.advance(base, history[lo:hi], current) or not audit.verify(current, batch):
                    raise ValueError("verification failed")
                base = current
            times[mode].append(perf_counter_ns() - start)
            counts[mode] = audit.counts
    return dict(times_ns=times, counts_including_setup=counts,
                ratio=median(times["fifo"])/median(times["flush"]))


if __name__ == "__main__":
    for name, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for fixed in (False, True):
            for seed in range(811, 817):
                result = warm(*workload(before, after, fixed, seed))
                print(json.dumps(dict(graph=name, fixed=fixed, seed=seed, **result)), flush=True)
