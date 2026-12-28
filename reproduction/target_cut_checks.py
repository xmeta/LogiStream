"""Verify recorded counts and repeat on new query samples without timing claims."""
import json
from pathlib import Path

from reproduction.target_cuts import load, pato, MODES, KINDS, run, workload


def checks():
    path = Path(__file__).resolve().parents[1] / "results/target-cuts-dev.jsonl"
    saved = {(d["graph"], d["kind"]): d for d in map(json.loads, path.read_text().splitlines())}
    for graph, loader in (("ENVO", load), ("PATO", pato)):
        before, after = list(loader())[-2:]
        for seed in (801, 802, 803, 804):
            for kind in KINDS:
                args = workload(before, after, kind, seed)
                stats = {m: run(*args, m)[1] for m in MODES}
                if seed == 801:
                    if stats != saved[graph, kind]["stats"]:
                        raise ValueError("recorded counts differ")
                else:
                    yield dict(graph=graph, kind=kind, seed=seed, stats=stats)


if __name__ == "__main__":
    for row in checks():
        print(json.dumps(row), flush=True)
