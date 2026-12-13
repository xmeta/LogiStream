"""Reproducible #72 bounded comparison. Standard library only."""
from collections import Counter
from fractions import Fraction as F
from itertools import combinations_with_replacement, product
import json
from math import prod
from random import Random

from reproduction.dependent_bounds import Model, ONE, Refusal, evaluate, prepare


def contrasts(model, query):
    """Deliberately naive counterbaselines on raw occurrences, not defaults."""
    prepare(model, query)
    midpoint = {k: (l + u) / 2 for k, (l, u) in model.roots}
    midpoint.update({k: F(v) for k, v in model.fixed})
    scalar, independent = midpoint.copy(), midpoint.copy()
    for name, op, args in model.gates:
        # For [0,1] rationals, complementation cannot enlarge a denominator;
        # product numerator and denominator fit in the sum of operand widths.
        if sum(independent[a].denominator.bit_length() for a in args) > 4096:
            raise Refusal("contrast_capacity")
        if op == "and":
            scalar[name] = min(scalar[a] for a in args)
            independent[name] = prod(independent[a] for a in args)
        else:
            scalar[name] = max(scalar[a] for a in args)
            independent[name] = ONE - prod(ONE - independent[a] for a in args)
    return scalar[query], independent[query]


def cases():
    grid = (F(0), F(1, 2), F(1))
    intervals = tuple(combinations_with_replacement(grid, 2))
    for a, b, op, links in product(intervals, intervals, ("and", "or"),
                                   ((), (("a", "b"),))):
        yield "grid", Model((("a", a), ("b", b)), (("q", op, ("a", "b")),), links)
    for a, op in product(intervals, ("and", "or")):
        yield "shared", Model((("a", a),), (("q", op, ("a", "a")),))
    for joint, op in product((F(0), F(1, 10), F(2, 5), F(1, 2)), ("and", "or")):
        yield "joint", Model((("a", (F(3, 5),) * 2), ("b", (F(1, 2),) * 2)),
                             (("q", op, ("a", "b")),), joint=("a", "b", (joint,) * 2))
    rng = Random(7201)
    for _ in range(10):
        roots = tuple((key, (F(rng.randrange(1, 10), 10),) * 2) for key in "abc")
        gates = tuple((key, rng.choice(("and", "or")), args) for key, args in
                      (("x", ("a", "b")), ("y", ("a", "c")), ("q", ("x", "y"))))
        yield "sample", Model(roots, gates)


def report():
    counts, refusals, by_group = Counter(), Counter(), Counter()
    widths = Counter()
    costs = Counter()
    for group, model in cases():
        by_group[group] += 1
        row = evaluate(model, "q")
        if row["status"] != "OK":
            if row["reason"] != "inconsistent":
                raise AssertionError((model, row))
            refusals[group] += 1
            continue
        scalar, independent = contrasts(model, "q")
        l, u = row["exact"]
        for method, (a, b) in (("scalar", (scalar, scalar)),
                               ("occurrence_product", (independent, independent)),
                               ("interval", row["outer"]), ("oracle", row["exact"])):
            widths[method] += b - a
            counts[method] += int(a <= l and u <= b)
        costs["candidate_bases"] += row["bases"]
        for field in ("bases", "worlds", "matrix_cells", "gates"):
            costs["max_" + field] = max(costs["max_" + field], row[field])
    n = sum(by_group.values()) - sum(refusals.values())
    return {"seed": 7201, "cases": dict(by_group), "inconsistent": dict(refusals),
            "feasible": n, "feasible_cost": dict(costs),
            "methods": {key: {"covers_exact": counts[key], "mean_width": str(width / n)}
                        for key, width in widths.items()}}


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True, indent=2))
