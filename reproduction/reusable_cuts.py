"""Frozen moving-bridge experiment. See docs/reusable-cuts.md."""
import json
from pathlib import Path
import platform
from random import Random
from statistics import median
import sys
import tracemalloc

from logistream.experiments.reusable_cuts import CutMemory
from reproduction.point_reachability import oracle, run

ROUTES = ("early", "both", "filtered", "drop", "count")


FOLLOW = ("both", "drop", "count", "portal")


def stream(seed, groups, n=4096):
    rng, questions = Random(seed), Random(seed + 10000)
    vertices = list(range(n))
    rng.shuffle(vertices)
    width = n // groups
    blocks = [vertices[i:i + width] for i in range(0, n, width)]
    initial, bridges = [], []
    for i, block in enumerate(blocks):
        for j, x in enumerate(block):
            initial.extend([(False, x, block[(j + 1) % width]),
                            (False, x, rng.choice(block)), (False, x, rng.choice(block))])
        initial[-1] = False, block[0], blocks[(i + 1) % groups][0]
        bridges.append(len(initial) - 1)
    batches = []
    for step in range(128):
        slot = bridges[step % groups]
        fact = initial[slot] if step // groups % 2 else None
        queries = [(questions.randrange(n), questions.randrange(n)) for _ in range(8)]
        batches.append((slot, fact, queries))
    return initial, batches


def trial(groups, seed):
    routes = FOLLOW if seed >= 511 else ROUTES
    initial, batches = stream(seed, groups)
    truth = oracle(initial, batches)
    times = {r: [] for r in routes}
    hits = {r: [] for r in routes if r in ("count", "drop", "portal")}
    peaks = {}
    for rep in range(3):
        offset = (seed + rep) % len(routes)
        for r in routes[offset:] + routes[:offset]:
            factory = CutMemory if r in hits else None
            times[r].append(run(r, initial, batches, truth, factory=factory, stats=hits.get(r)))
    if seed in (411, 511):
        for r in routes:
            tracemalloc.start()
            try:
                peaks[r] = run(r, initial, batches, factory=CutMemory if r in hits else None)
            finally:
                tracemalloc.stop()
    print(groups, seed, flush=True)
    return dict(groups=groups, seed=seed, times=times, hits=hits, peaks=peaks,
                absent=sum(not p for batch in truth for p, _ in batch))


def summary(rows):
    if len(rows) != 18:
        raise ValueError("panel size")
    first = rows[0]["seed"]
    if first not in (411, 511):
        raise ValueError("unexpected seed")
    follow = first == 511
    routes = FOLLOW if follow else ROUTES
    for groups in (2, 8, 1):
        panel = [r for r in rows if r["groups"] == groups]
        if [r["seed"] for r in panel] != list(range(first, first + 6)):
            raise ValueError("seeds")
        values = []
        ratios = []
        for row in panel:
            for r in routes:
                if len(row["times"][r]) != 3:
                    raise ValueError("missing repetition")
            for h in row["hits"].values():
                if len(h) != 3 or len(set(map(tuple, h))) != 1 or not 0 <= h[0][1] <= h[0][0] <= row["absent"]:
                    raise ValueError("invalid hit counts")
            v = [[median(t[i] for t in row["times"][r]) / 1e6 for r in routes]
                 for i in (0, 2)]
            values.append(v)
            if follow:
                b, d, e, f = v[0]
                ratios.append((f / b, f / min(d, e)))
            else:
                a, b, c, d, e = v[0]
                ratios.append((e / (min(a, b, c) if groups != 1 else b), e / d))
        if follow:
            print("portal", [sum(r["hits"]["portal"][0][i] for r in panel) for i in range(3)])
        print(groups, "absent", sum(r["absent"] for r in panel),
              "hits/restored", [sum(r["hits"]["count"][0][i] for r in panel) for i in (0, 1)],
              "drop", sum(r["hits"]["drop"][0][0] for r in panel))
        for i in (0, 1):
            print([round(median(v[i][j] for v in values), 2) for j in range(len(routes))])
        print([round(panel[0]["peaks"][r] / 2**20, 2) for r in routes])
        print("passes", sum((x <= 1.25 if groups == 1 else x <= .5 and y < 1) for x, y in ratios),
              [(round(x, 3), round(y, 3)) for x, y in ratios])


if __name__ == "__main__":
    if sys.argv[1] == "summary":
        with open(sys.argv[2], encoding="utf8") as f:
            summary(json.load(f)["rows"])
    else:
        output = Path(sys.argv[1])
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists():
            raise FileExistsError(output)
        first = 511 if "--portal" in sys.argv else 411
        rows = [trial(g, s) for g in (2, 8, 1) for s in range(first, first + 6)]
        with output.open("x", encoding="utf8", newline="\n") as f:
            json.dump(dict(python=sys.version, platform=platform.platform(), rows=rows), f, indent=2)
            f.write("\n")
        summary(rows)
