"""Account separately for full history replay on a synthetic layered graph."""
import json
from random import Random
from statistics import median
from time import perf_counter_ns

from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.row_first import trial


def main():
    rng = Random(1391)
    # All targets have incoming records. Even/odd components are disconnected.
    initial = [(False, x, x + 64 + d) for x in range(64 * 7)
               for d in (0, 2) if x % 64 + d < 64]
    for roots in (1, 64):
        queries = [(rng.randrange(roots), 448 + rng.randrange(64)) for _ in range(4096)]
        row = trial(initial, [(len(initial), None, queries)], 1, 1391, repeats=9)
        times = []
        for _ in range(9):
            start = perf_counter_ns()
            m = RowFirst()
            for slot, fact in enumerate(initial):
                m.update(slot, fact)
            m.update(len(initial), None)
            claims = [(q, m.ask(*q)) for q in queries]
            split = perf_counter_ns()
            if not verify_batch(m.history, m.tip, claims):
                raise ValueError("unexpected replay mismatch")
            times.append([split - start, perf_counter_ns() - split])
        print(json.dumps(dict(row, roots=roots, produce_and_audit_ns=times,
                              median_total_ns=median(sum(t) for t in times))))


if __name__ == "__main__":
    main()
