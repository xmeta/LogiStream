"""Roots that recur every second version defeat one-generation retention."""
import json
import sys

from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.adaptive_audit import compare


def alternating(grace=False):
    m = RowFirst()
    for x in range(96):
        m.update(x, (False, x, x + 1))
    stages = []
    start = 0
    for i in range(16):
        m.update(100, (False, 200, 201 + i))
        roots = range(32 * (i % 2), 32 * (i % 2 + 1))
        claims = [((x, 96), m.ask(x, 96)) for x in roots]
        for (x, _), answer in claims:
            if answer.path != tuple(range(x + 1, 97)):
                raise ValueError("chain witness mismatch")
        stages.append((start, len(m.history), m.tip, claims))
        start = len(m.history)
    return compare(m.history, stages, grace=grace)


if __name__ == "__main__":
    print(json.dumps(alternating(grace="--grace" in sys.argv)))
