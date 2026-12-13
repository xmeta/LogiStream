"""Research control: reuse only the ordered head map of Python demand evaluation."""
from collections import Counter
from hashlib import sha256
import json
import platform
from statistics import median
from time import perf_counter_ns

from logistream.core.demand_core import Index
from logistream.core.proof_tasks import Config, generate, oracle
from logistream.core.semantic_core import Snapshot, verify

BASE = "aa6fcac4a5993030fc0c22af2b3541f3b292b389"
CONFIG = Config(depth=7, branch=2, distractors=4, constants=32)
CASES = range(18800, 18824)
TRIALS = 4


class Bound(Index):
    """Borrow a trusted Index's map only for the same immutable ordered rules."""
    def __init__(self, snap, prior):
        if prior is None or prior.snap.rules != snap.rules:
            super().__init__(snap)
            self.built = True
        else:
            self.snap, self.identity, self.head = snap, snap.identity, prior.head
            self.built = False


def inputs(task, mode, count):
    s, q = task.snapshot, task.query
    first = Snapshot(s.version, s.facts, s.rules)
    if mode == "same":
        return [first] * count
    out = [first]
    for n in range(1, count):
        rules, facts = s.rules, s.facts
        if mode == "facts":
            facts = frozenset() if n % 2 else s.facts
        elif mode == "reorder":
            if n % 2:
                rules = rules[::-1]
        elif mode == "edit":
            if n % 2:
                rules = tuple(r for r in rules if r[0] != q)
        else:
            raise ValueError(mode)
        out.append(Snapshot(s.version + n, facts, rules))
    return out


def batch(seq, q, reuse):
    prior = None
    rows = []
    for snap in seq:
        index = Bound(snap, prior)
        result = index.checked(q)
        rows.append((index.identity, result, index.built))
        if reuse:
            prior = index
    return rows


def study():
    tasks = [generate("test", i, CONFIG) for i in CASES]
    result = {}
    for mode, count in [("same", 1), ("same", 4), ("same", 16),
                        ("facts", 16), ("reorder", 16), ("edit", 16)]:
        totals = Counter()
        digest = sha256()
        times = []
        for trial in range(TRIALS):
            elapsed = [0, 0]
            for i, task in enumerate(tasks):
                q = task.query
                pair = {}
                for route in ((i + trial) % 2, 1 - (i + trial) % 2):
                    seq = inputs(task, mode, count)
                    start = perf_counter_ns()
                    rows = batch(seq, q, route)
                    elapsed[route] += perf_counter_ns() - start
                    pair[route] = rows
                    del rows
                previous = None
                for snap, cold, hot in zip(seq, pair[0], pair[1], strict=True):
                    identity, (status, proof, metrics), built = hot
                    if built != (snap.rules != previous):
                        raise AssertionError("unexpected index reuse")
                    previous = snap.rules
                    if cold[:2] != hot[:2] or not cold[2] or identity != snap.identity:
                        raise AssertionError("paired result mismatch")
                    if status != ("PROVED" if oracle(snap, q) else "NONDERIVED"):
                        raise AssertionError("oracle disagreement")
                    if proof and not verify(snap, identity, q, proof):
                        raise AssertionError("invalid proof")
                    if bool(proof) != (status == "PROVED"):
                        raise AssertionError("unexpected evidence")
                    if not trial:
                        totals.update(metrics)
                        totals[status] += 1
                        totals["rebuild_entries"] += len(snap.rules)
                        totals["reuse_entries"] += len(snap.rules) * built
                        totals["reuse_builds"] += built
                        digest.update(json.dumps([q, hot], sort_keys=True).encode())
            times.append([round(ns / (1000 * count * len(tasks)), 2) for ns in elapsed])
        result[f"{mode}-{count}"] = dict(
            queries=count * len(tasks), counts=dict(totals), sha256=digest.hexdigest(),
            mean_us_pairs=times, median_us=[median(col) for col in zip(*times)])
    return dict(base=BASE, python=platform.python_version(), system=platform.system(),
                cases=[CASES.start, CASES.stop], trials=TRIALS, groups=result)


if __name__ == "__main__":
    print(json.dumps(study(), indent=2, sort_keys=True))
