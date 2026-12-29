"""#69: the fixed conditions of docs/neural-crossover-protocol.md and their index ranges.

    python -m reproduction.neural_crossover_tasks dev     # build every dev task, check overlaps

Only the dev ranges are built here. The test ranges are for the one confirmation run; building
them belongs to that run (the protocol forbids trying them out), so ``check_test`` exists but
is not called by this module's command or its tests.
"""
from dataclasses import asdict
import sys

from logistream.core import proof_tasks as v1
from logistream.core import proof_tasks_v2 as v2

PER_CONDITION = 200
CENTER = v2.ConfigV2()
_VARIED = (("constants", 16), ("constants", 40), ("depth", 3), ("depth", 10), ("branch", 1),
           ("branch", 3), ("distractors", 1), ("distractors", 8), ("relevant", 0.0),
           ("relevant", 1.0), ("alternatives", 0), ("alternatives", 3), ("shared", 0.5),
           ("cycle", True), ("negative", 0.25), ("negative", 0.75))
V2_CONDITIONS = {"C00": CENTER} | {
    f"C{i + 1:02d}": v2.ConfigV2(**(asdict(CENTER) | {k: v})) for i, (k, v) in enumerate(_VARIED)}
# The Stage B cells (logistream/experiments/stage_b.py CELLS, which imports PyTorch, so the
# values are repeated here and the tests compare them with that file's source).
V1_CONDITIONS = {"G": v1.Config(depth=8, branch=1, distractors=4, constants=20),
                 "H": v1.Config(depth=6, branch=2, distractors=3, constants=24),
                 "I": v1.Config(depth=10, branch=1, distractors=6, constants=24)}
TEST_START = {"v2": 20000, "v1": 24000}
DEV_START = {"v2": 30000, "v1": 34000}
# Index ranges of proof_tasks v1 already used elsewhere (docs/neural-crossover-protocol.md).
V1_USED = {"train": [(0, 64000)],
           "dev": [(0, 400), (9100, 9356), (9600, 9856)],
           "test": [(0, 1500), (7000, 7256), (12000, 12384), (18800, 18896)]}


def conditions():
    """(name, generator, config) in the protocol's table order."""
    return ([(n, "v2", c) for n, c in V2_CONDITIONS.items()]
            + [(n, "v1", c) for n, c in V1_CONDITIONS.items()])


def index_range(name, split):
    names = [n for n, g, _ in conditions() if g == generator(name)]
    start = (TEST_START if split == "test" else DEV_START)[generator(name)]
    lo = start + PER_CONDITION * names.index(name)
    return range(lo, lo + PER_CONDITION)


def generator(name):
    return "v2" if name in V2_CONDITIONS else "v1"


def task(name, split, index):
    config = dict((n, c) for n, _, c in conditions())[name]
    gen = v2.generate if generator(name) == "v2" else v1.generate
    return gen(split, index, config)


def overlaps():
    """Problems with the index plan itself (no task is built)."""
    out = []
    for split in ("dev", "test"):
        seen = {}
        for name, gen, _ in conditions():
            r = index_range(name, split)
            for other, (g2, r2) in seen.items():
                if g2 == gen and r.start < r2.stop and r2.start < r.stop:
                    out.append(f"{split}: {name} overlaps {other}")
            seen[name] = (gen, r)
            if gen == "v1":
                for lo, hi in V1_USED[split]:
                    if r.start < hi and lo < r.stop:
                        out.append(f"{split}: {name} overlaps used v1 range {lo}-{hi - 1}")
    return out


def duplicates(tasks):
    """Fingerprint and shape collisions among the given tasks: [(kind, task_a, task_b)]."""
    out, first = [], {}
    for name, t in tasks:
        for kind, key in (("fingerprint", t.fingerprint),
                          ("shape", v1.shape(t.snapshot, t.query))):
            if (kind, key) in first:
                out.append((kind, first[(kind, key)], f"{name}/{t.split}/{t.seed}"))
            else:
                first[(kind, key)] = f"{name}/{t.split}/{t.seed}"
    return out


def dev_tasks(limit=None):
    for name, _, _ in conditions():
        for i in list(index_range(name, "dev"))[:limit]:
            yield name, task(name, "dev", i)


def check_dev(limit=None):
    """Build the dev tasks and compare them with each other and with the used v1 dev range of the
    same Stage B cells (dev 200-399). Returns (number of tasks, problems)."""
    tasks = list(dev_tasks(limit))
    used = [(f"stage-b-{n}", v1.generate("dev", i, c))
            for n, c in V1_CONDITIONS.items() for i in range(200, 400)[:limit]]
    problems = overlaps() + [f"{k}: {a} = {b}" for k, a, b in duplicates(tasks + used)
                             if k == "fingerprint"]
    return len(tasks), problems


def check_test():
    """For the confirmation run only: the same check on the test ranges, against the used v1
    test ranges of the Stage B cells. Not called here."""
    tasks = [(n, task(n, "test", i)) for n, _, _ in conditions() for i in index_range(n, "test")]
    used = [(f"stage-b-{n}", v1.generate("test", i, c))
            for n, c in V1_CONDITIONS.items() for i in range(0, 1000)]
    return overlaps() + [f"{k}: {a} = {b}" for k, a, b in duplicates(tasks + used)
                         if k == "fingerprint"]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv != ["dev"]:
        raise SystemExit("usage: python -m reproduction.neural_crossover_tasks dev")
    n, problems = check_dev()
    for p in problems:
        print("PROBLEM:", p)
    print(f"neural crossover dev tasks: {n} built, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
