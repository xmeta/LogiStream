"""Compare verification after initialization with stable and switching roots."""
import json
import sys
from statistics import median
from time import perf_counter_ns

from logistream.experiments.adaptive_audit import AdaptiveAudit, GraceAudit
from logistream.experiments.incremental_audit import IncrementalAudit
from reproduction.incremental_audit import load, pato, workload


def compare(history, stages, *, grace=False):
    modes = ["flush", "fifo", "demand"]
    if grace:
        modes.append("grace")
    times = {m: [] for m in modes}
    counts = {}
    for i in range(8 if grace else 6):
        k = i % len(modes)
        for mode in modes[k:] + modes[:k]:
            if mode == "grace":
                audit = GraceAudit()
            elif mode == "demand":
                audit = AdaptiveAudit()
            else:
                audit = IncrementalAudit(retain=mode == "fifo")
            _, end, base, first = stages[0]
            if not audit.advance(bytes(32), history[:end], base) or not audit.verify(base, first):
                raise ValueError("initial replay failed")
            start = perf_counter_ns()
            for lo, hi, tip, claims in stages[1:]:
                if not audit.advance(base, history[lo:hi], tip) or not audit.verify(tip, claims):
                    raise ValueError("candidate mismatch")
                base = tip
            times[mode].append(perf_counter_ns() - start)
            counts[mode] = audit.counts
    return dict(times_ns=times, counts_including_setup=counts,
                ratios={m: median(t)/median(times["flush"]) for m, t in times.items()})


def main(grace=False):
    for name, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for seed in range(831, 837) if grace else range(821, 827):
            history, moving = workload(before, after, False, seed)
            other, fixed = workload(before, after, True, seed)
            if history != other:
                raise ValueError("mismatched revisions")
            switch = [s if (i // 4) % 2 else m
                      for i, (s, m) in enumerate(zip(fixed, moving, strict=True))]
            for kind, stages in (("moving", moving), ("fixed", fixed), ("switch", switch)):
                result = compare(history, stages, grace=grace)
                print(json.dumps(dict(graph=name, kind=kind, seed=seed, **result)), flush=True)


if __name__ == "__main__":
    main(grace="--grace" in sys.argv)
