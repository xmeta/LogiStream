"""Fresh-query comparison of periodic and early wakeup, including detector overhead."""
import json
from itertools import permutations
from time import process_time_ns

from reproduction.target_sleep import BUDGET, cases, delays, load, pato, run

MODES = ("short", "sleep", "recent")
SEED = 809


def measure(args):
    kind, initial, base, groups = args
    stats, first = {}, {}
    times = {k: [] for k in MODES}
    for mode in MODES:
        _, stats[mode], hits = run(mode, initial, base, groups, trace=True)
        if kind.endswith("-switch"):
            first[mode] = delays(hits)
    for order in permutations(MODES):
        for mode in order:
            start = process_time_ns()
            elapsed, counts, _ = run(mode, initial, base, groups)
            cpu = process_time_ns() - start
            if counts != stats[mode]:
                raise ValueError("inconsistent replay")
            times[mode].append([elapsed, cpu])
    return dict(kind=kind, budget=BUDGET, seed=SEED, stats=stats, first_hit=first,
                questions=sum(len(qs) for _, _, qs in groups), times_ns=times)


if __name__ == "__main__":
    for name, loader in (("ENVO", load), ("PATO", pato)):
        for args in cases(*list(loader())[-2:], SEED):
            print(json.dumps(dict(graph=name, **measure(args))), flush=True)
