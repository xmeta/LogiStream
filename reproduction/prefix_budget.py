"""Follow-up after observing the long-path reconstruction penalty."""
import json
from statistics import median

from reproduction.proof_budget import chain, run, stage_inputs, load, pato

MODES = ("flat", "compact", "prefix")


def compare(history, stages, budget, seed):
    runs = {k: [] for k in MODES}
    for i in range(6):
        shift = (i + seed) % len(MODES)
        for k in MODES[shift:] + MODES[:shift]:
            runs[k].append(run(history, stages, budget, k))
    times = {k: median(t[0] for t in v) for k, v in runs.items()}
    return dict(seed=seed, budget=budget, runs=runs,
                ratios={k: t/times["compact"] for k, t in times.items()})


if __name__ == "__main__":
    for churn in (False, True):
        history, stages = chain(churn)
        for budget in (8192, 32768, 131072):
            print(json.dumps(dict(graph="chain", kind="replace" if churn else "stable",
                                  **compare(history, stages, budget, 871))), flush=True)
    for graph, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for seed in range(871, 875):
            history, stages = stage_inputs(before, after, seed, "mixed")
            for budget in (8192, 32768):
                print(json.dumps(dict(graph=graph, kind="mixed",
                                      **compare(history, stages, budget, seed))), flush=True)
