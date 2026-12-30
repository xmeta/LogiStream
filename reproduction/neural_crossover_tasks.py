"""#69: the fixed conditions of docs/neural-crossover-protocol.md and their index ranges.

    python -m reproduction.neural_crossover_tasks dev     # build every dev task, check overlaps

Only the dev ranges are built here. The test ranges are for the one confirmation run; building
them belongs to that run (the protocol forbids trying them out), so ``check_test`` exists but
is not called by this module's command or its tests.
"""
from dataclasses import asdict
import itertools
import sys

from logistream.core import proof_tasks as v1
from logistream.core import proof_tasks_v2 as v2

# Problems per condition. The dev split keeps 200; the confirmation (test) split has 810, which
# the owner chose on 2026-12-30 after the dev estimate: with no discordant pairs, the decision-
# rate interval reaches -1 point at 804 problems (docs/neural-crossover-protocol.md).
PER_CONDITION = {"dev": 200, "test": 810}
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
TEST_START = {"v2": 40000, "v1": 60000}
DEV_START = {"v2": 30000, "v1": 34000}
# Every proof_tasks v1 configuration used elsewhere in the repository. The Stage A grid is
# stage_a_baselines.GRID (A-F); "R" is the index_reuse / timed_horn configuration.
_GRID = (v1.Config(depth=2), v1.Config(depth=3), v1.Config(depth=4, constants=14),
         v1.Config(depth=3, distractors=4, constants=14), v1.Config(depth=5, constants=18),
         v1.Config(depth=4, distractors=4, constants=18))
USED_CONFIGS = dict(zip("ABCDEF", _GRID)) | V1_CONDITIONS | {
    "R": v1.Config(depth=7, branch=2, distractors=4, constants=32)}
# Ledger of v1 tasks already used: (split, start, stop, configs, sources). Every module outside
# tests/ that calls proof_tasks.generate is named in some entry (checked by the tests). Stage D's
# test range is reserved even though it was never generated.
LEDGER = (
    ("train", 0, 64000, "ABCDEF", ("logistream/experiments/stage_a_model.py",
                                   "logistream/experiments/stage_b.py", "logistream/experiments/stage_c.py",
                                   "logistream/experiments/stage_d.py", "reproduction/stage_a_leakage.py")),
    ("dev", 0, 200, "ABCDEF", ("logistream/experiments/stage_a_baselines.py",
                               "logistream/experiments/stage_a_model.py")),
    ("dev", 200, 400, "GHI", ("logistream/experiments/stage_b.py", "logistream/experiments/stage_c.py",
                              "logistream/experiments/stage_d.py")),
    ("dev", 0, 256, "H", ("logistream/benchmarks/horn_suspension.py", "reproduction/horn_suspension_dev.py")),
    ("dev", 9100, 9356, "H", ("reproduction/horn_reserve.py",)),
    ("dev", 9600, 9856, "H", ("reproduction/horn_delta.py",)),
    ("test", 0, 500, "ABCDEFGHI", ("logistream/experiments/stage_a_model.py", "logistream/experiments/stage_b.py",
                                   "reproduction/stage_a_diagnostics.py", "reproduction/stage_a_leakage.py",
                                   "reproduction/stage_b_audit.py", "reproduction/check_stage_b_blockers.py",
                                   "reproduction/stage_b_negative_diagnostic.py")),
    ("test", 500, 1000, "ABCDEFGHI", ("logistream/experiments/stage_c.py",)),
    ("test", 1000, 1500, "ABCDEFGHI", ("logistream/experiments/stage_d.py",)),
    ("test", 7000, 7256, "H", ("reproduction/horn_budget_followup.py",)),
    ("test", 12000, 12384, "H", ("reproduction/horn_cut_witness.py",)),
    ("test", 18800, 18896, "R", ("reproduction/index_reuse.py", "reproduction/timed_horn.py")),
)
V1_USED = {s: [(lo, hi) for s2, lo, hi, _, _ in LEDGER if s2 == s] for s in ("train", "dev", "test")}


def conditions():
    """(name, generator, config) in the protocol's table order."""
    return ([(n, "v2", c) for n, c in V2_CONDITIONS.items()]
            + [(n, "v1", c) for n, c in V1_CONDITIONS.items()])


def index_range(name, split):
    names = [n for n, g, _ in conditions() if g == generator(name)]
    start = (TEST_START if split == "test" else DEV_START)[generator(name)]
    n = PER_CONDITION[split]
    lo = start + n * names.index(name)
    return range(lo, lo + n)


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


def used_tasks(splits, limit=None):
    """The v1 tasks of the ledger in the given splits, under every configuration of each entry
    (``limit`` takes the first indices of each entry, for quick tests only)."""
    for split, lo, hi, names, _ in LEDGER:
        if split in splits:
            for name in names:
                for i in list(range(lo, hi))[:limit]:
                    yield f"used-{name}", v1.generate(split, i, USED_CONFIGS[name])


def _fingerprint_problems(new, others):
    """Fingerprint collisions that involve a new task. Used tasks may repeat among themselves
    (overlapping ledger entries name the same task twice); that is not a problem here.

    ``new`` is read once and kept as fingerprints only; ``others`` is streamed, so the whole
    history never has to be in memory at once.
    """
    mine, out = {}, []
    for name, t in new:
        label = f"{name}/{t.split}/{t.seed}"
        if t.fingerprint in mine:
            out.append(f"fingerprint: {mine[t.fingerprint]} = {label}")
        else:
            mine[t.fingerprint] = label
    for name, t in others:
        if t.fingerprint in mine:
            out.append(f"fingerprint: {name}/{t.split}/{t.seed} = {mine[t.fingerprint]}")
    return out


def check_dev(limit=None):
    """Build the dev tasks and compare them with each other and with every used v1 dev task of
    the ledger. Returns (number of new tasks, problems)."""
    tasks = list(dev_tasks(limit))
    return len(tasks), overlaps() + _fingerprint_problems(tasks, used_tasks({"dev"}, limit))


def check_test():
    """For the confirmation run only, and only after the owner approves it: build the test tasks
    and compare them with each other, with the new dev tasks and with every used v1 task of the
    ledger in all splits (train included; this takes a while). Not called here."""
    tasks = ((n, task(n, "test", i)) for n, _, _ in conditions() for i in index_range(n, "test"))
    others = itertools.chain(dev_tasks(), used_tasks({"train", "dev", "test"}))
    return overlaps() + _fingerprint_problems(tasks, others)


def relevant_profile(name, limit=None):
    """Measured share of distractor rules that are relevant, over the dev tasks of a v2 condition
    (the ``relevant`` knob is a per-event probability, not this share)."""
    rel = irr = 0
    for i in list(index_range(name, "dev"))[:limit]:
        _, stats = v2.generate_with_stats("dev", i, V2_CONDITIONS[name])
        rel, irr = rel + stats["relevant"], irr + stats["irrelevant"]
    return rel / (rel + irr) if rel + irr else None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv != ["dev"]:
        raise SystemExit("usage: python -m reproduction.neural_crossover_tasks dev")
    n, problems = check_dev()
    for p in problems:
        print("PROBLEM:", p)
    for name in V2_CONDITIONS:
        share = relevant_profile(name)
        print(f"{name}: relevant share of distractor rules "
              + ("n/a" if share is None else f"{share:.3f}"))
    print(f"neural crossover dev tasks: {n} built, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
