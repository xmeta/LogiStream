"""Compare age-based eviction with LRU and consecutive bypass."""
import json
import sys

from reproduction.recheck_admission_dev import ROOT
from reproduction.recheck_bypass import Bank
from reproduction.recheck_bypass_dev import cells, measure, preflight, ratios, verify
from reproduction.recheck_victim import VictimBank

ARMS = ("fresh", "lru", "consecutive", "second_newest", "newest")


def factory(**kwargs):
    return (Bank if kwargs["policy"] in ("lru", "consecutive") else VictimBank)(**kwargs)


def cases():
    for name, mode, specs, expected in cells():
        yield name, mode, specs, expected
        if name == "D_cycle5":
            for label, suffix in (("H_pair", [4, 0] * 8), ("I_shift", [4, 0, 1, 2] * 5)):
                order = [0, 1, 2, 3] + suffix
                yield label, mode, [specs[i] for i in order], [expected[i] for i in order]


def experiment():
    data = list(cases())
    refs = [preflight(s, m, e, ARMS, factory) for _, m, s, e in data]
    for (name, mode, specs, _), ref in zip(data, refs, strict=True):
        print(json.dumps(measure(name, mode, specs, ref, factory)), flush=True)


def check():
    path = ROOT / "results/recheck-victim.jsonl"
    rows = list(map(json.loads, path.read_text().splitlines()))
    verify(rows, cases(), ARMS, factory)
    for row in rows:
        values = [row["series"][0], row["mode"]]
        for arm in ARMS[1:]:
            stats = row["stats"][arm]
            values.append(f"{stats['checked']}/{stats['ticks']}")
        for arm in ARMS[2:]:
            values.append("/".join(f"{v:.3f}" for v in ratios(row, arm)))
        yield "|" + "|".join(values) + "|"


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(*check(), sep="\n")
    else:
        experiment()
