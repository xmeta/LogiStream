"""Small matched structural contrasts, not a timing or holdout study (#204)."""
from itertools import product
import json

from reproduction.horn_budget_solver import Query, oracle, run

ROUTES = ("indexed", "slice_resume", "goal_cut_or_indexed", "suspended")
CAPS = (64, 96, 128, 160, 192, 224, 256, 320)


def cases():
    # The last dependency is a dead leaf, a 2-cycle or an 8-cycle.
    # Keep all eight gate producers even when seven are not demanded.
    for size, shared in product((0, 2, 8), (False, True)):
        tail = 8 - size
        links = tuple((i, (10 if shared else 10 + i, i + 1 if i < 7 else tail))
                      for i in range(8))
        gates = tuple((10 + i, (20 + i,)) for i in range(8))
        rules = links + ((7, (30,)),) + gates
        for support in (False, True):
            facts = frozenset(range(20, 28)) | {30 if support else 31}
            yield (size, shared, support), Query(facts, rules, 0)


def compare(cap):
    totals = {r: dict(positive=0, negative=0, unknown=0, check_stop=0,
                      index=0, slice=0, search=0, check=0) for r in ROUTES}
    recovered, lost = [], []
    for key, query in cases():
        yes = oracle(query)
        if yes != key[2]:
            raise ValueError("fixture disagrees with full closure")
        expected = "VERIFIED" if yes else "NONDERIVED"
        completed = {}
        for route in ROUTES:
            row = run(query, route, cap)
            if row["status"] not in ("UNKNOWN", expected):
                raise ValueError("decision disagrees with full closure")
            stats = totals[route]
            completed[route] = row["status"] == expected
            if completed[route]:
                stats["positive" if yes else "negative"] += 1
            else:
                stats["unknown"] += 1
                stats["check_stop"] += row["stop"] == "check"
            for phase in ("index", "slice", "search", "check"):
                stats[phase] += row[phase]
        before, after = completed["goal_cut_or_indexed"], completed["suspended"]
        if before != after:
            (recovered if after else lost).append(key)
    return dict(routes=totals, recovered=recovered, lost=lost)


if __name__ == "__main__":
    print(json.dumps({cap: compare(cap) for cap in CAPS}, indent=2))
