"""Paired structural replay of a one-target wakeup signal, without timing claims."""
import json
from pathlib import Path

from reproduction.target_sleep import cases, delays, load, pato, run, SEED


def replay():
    root = Path(__file__).resolve().parents[1] / "results"
    saved = {}
    for name in ("dev", "seeds"):
        for row in map(json.loads, (root / f"target-sleep-{name}.jsonl").read_text().splitlines()):
            saved[row["graph"], row["seed"], row["kind"]] = row
    for name, loader in (("ENVO", load), ("PATO", pato)):
        before, after = list(loader())[-2:]
        for seed in range(SEED, SEED+4):
            for kind, initial, base, groups in cases(before, after, seed):
                expected = saved.pop((name, seed, kind))
                stats = {}
                first = {}
                for mode in ("sleep", "watch", "recent"):
                    _, stats[mode], hits = run(mode, initial, base, groups, trace=True)
                    if kind.endswith("-switch"):
                        first[mode] = delays(hits)
                if stats["sleep"] != expected["stats"]["sleep"] or (
                        first.get("sleep") != expected["first_hit"].get("sleep")):
                    raise ValueError("baseline mismatch")
                yield dict(graph=name, seed=seed, kind=kind, stats=stats, first_hit=first)
    if saved:
        raise ValueError("unmatched workloads")


if __name__ == "__main__":
    for record in replay():
        print(json.dumps(record), flush=True)
