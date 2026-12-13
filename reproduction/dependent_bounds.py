"""Finite #72 experiment. One instance = one synthetic probability space.

Names identify events, not independent samples. Only roots may be given
marginals; all hard implications and optional pair observations are explicit.
No kernel certificates are read or issued here.
"""
from dataclasses import dataclass
from fractions import Fraction as F
from itertools import combinations, product
from math import comb

ZERO, ONE = F(0), F(1)
UNIT = (ZERO, ONE)


@dataclass(frozen=True)
class Model:
    # Unique evidence ID -> interval, within one fixed time/model/scope.
    roots: tuple
    # Topologically ordered (name, "and"|"or", tuple of names).
    gates: tuple = ()
    # Trusted constraints on root events. Not learned, not reversible.
    implies: tuple = ()
    # Optional observation P(A and B), not evidence for independence.
    joint: tuple = ()
    # Separate dissent ledger. Never silently reconcile opposing reports.
    opposition: tuple = ()
    # Explicit formal constants; interval [1,1] is NOT a certificate.
    fixed: tuple = ()


class Refusal(Exception):
    pass


def require(test, why="invalid"):
    if not test:
        raise Refusal(why)


def interval(bounds):
    require(type(bounds) is tuple)
    lo, hi = bounds
    require(type(lo) is F and type(hi) is F and ZERO <= lo <= hi <= ONE)
    require(max(v.bit_length() for v in (lo.denominator, hi.denominator)) <= 64, "capacity")
    return lo, hi


def prepare(model, query):
    require(type(model) is Model and type(query) is str)
    require(all(type(x) is tuple for x in (model.roots, model.gates, model.implies,
                                          model.joint, model.fixed, model.opposition)))
    require(len(model.roots) <= 3 and len(model.fixed) <= 8 and
            len(model.gates) <= 32 and len(model.implies) <= 12, "capacity")
    for rows, arity in ((model.roots, 2), (model.gates, 3), (model.fixed, 2), (model.implies, 2)):
        require(all(type(row) is tuple and len(row) == arity for row in rows))
    names = set()
    roots = {}
    fixed = {}

    def register(name):
        require(type(name) is str and name and name not in names)
        names.add(name)

    for name, bounds in model.roots:
        register(name)
        roots[name] = interval(bounds)
    for name, value in model.fixed:
        register(name)
        require(type(value) is bool)
        fixed[name] = value
    for name, op, args in model.gates:
        require(op in ("and", "or") and type(args) is tuple and args)
        require(len(args) <= 16, "capacity")
        require(all(a in names for a in args), "cycle_or_missing")
        register(name)
    require(query in names)
    if model.opposition:
        raise Refusal("opposing_reports")
    if model.joint:
        a, b, bounds = model.joint
        require(a in roots and b in roots and a != b)
        interval(bounds)
    pending = set(roots) | set(fixed)
    order = []
    for a, b in model.implies:
        require(a in pending and b in pending)
    while pending:
        ready = sorted(pending - {b for a, b in model.implies if a in pending})
        require(ready, "cycle")
        pending.difference_update(ready)
        order.extend(ready)
    return roots, fixed, order


def frechet(op, xs):
    if op == "and":
        return max(ZERO, sum(lo for lo, _ in xs) - len(xs) + 1), min(hi for _, hi in xs)
    return max(lo for lo, _ in xs), min(ONE, sum(hi for _, hi in xs))


def propagate(model, query, roots, fixed, order):
    table = dict(roots)
    table.update({k: (F(v), F(v)) for k, v in fixed.items()})
    for a in order:
        for src, dst in model.implies:
            if src == a:
                lo, hi = table[dst]
                table[dst] = max(lo, table[src][0]), hi
                require(table[dst][0] <= hi, "inconsistent")
    # Intern commutative, idempotent nodes. Do not distribute or assume
    # independence when distinct gates depend on the same underlying root.
    alias = {name: name for name in table}
    intern = {}
    for name, op, args in model.gates:
        children = tuple(sorted({alias[a] for a in args}))
        rep = children[0] if len(children) == 1 else intern.setdefault((op, children), name)
        alias[name] = rep
        if rep == name:
            table[name] = frechet(op, [table[a] for a in children])
    return table[alias[query]], len(intern)


def solve(rows):
    """Exact square elimination; singular active sets are not vertices."""
    for j in range(len(rows)):
        k = next((i for i in range(j, len(rows)) if rows[i][j]), None)
        if k is None:
            return None
        rows[j], rows[k] = rows[k], rows[j]
        pivot = rows[j][j]
        rows[j] = [v / pivot for v in rows[j]]
        for i, row in enumerate(rows):
            if i != j and row[j]:
                rows[i] = [x - row[j] * y for x, y in zip(row, rows[j])]
    return [row[-1] for row in rows]


def oracle(model, query, roots, fixed, budget):
    # Raw Boolean evaluation, independent of aliasing and propagated bounds.
    worlds = []
    for bits in product((False, True), repeat=len(roots)):
        w = dict(zip(roots, bits)) | fixed
        if any(w[a] and not w[b] for a, b in model.implies):
            continue
        for name, op, args in model.gates:
            w[name] = (all if op == "and" else any)(w[a] for a in args)
        worlds.append(w)
    constraints = [([F(w[k]) for w in worlds], bounds) for k, bounds in roots.items()]
    if model.joint:
        a, b, bounds = model.joint
        constraints.append(([F(w[a] and w[b]) for w in worlds], bounds))
    n, m = len(worlds), len(constraints)
    # A vertex supported on k worlds needs k-1 independent active event
    # constraints in addition to normalization. Count before elimination.
    choices = [tuple(sorted(set(bounds))) for _, bounds in constraints]
    plans = [(active, ends) for k in range(min(n, m + 1))
             for active in combinations(range(m), k)
             for ends in product(*(choices[j] for j in active))]
    cost = sum(comb(n, len(active) + 1) for active, _ in plans)
    require(cost <= budget, "capacity")
    lo, hi = ONE, ZERO
    for active, ends in plans:
        k = len(active) + 1
        for ids in combinations(range(n), k):
            rows = [[ONE] * (k + 1)]
            for j, value in zip(active, ends):
                rows.append([constraints[j][0][i] for i in ids] + [value])
            p = solve(rows)
            if p is None or min(p) < 0:
                continue
            if any(not l <= sum(x * v[i] for i, x in zip(ids, p)) <= u
                   for v, (l, u) in constraints):
                continue
            mass = sum((x for i, x in zip(ids, p) if worlds[i][query]), ZERO)
            lo, hi = min(lo, mass), max(hi, mass)
    require(lo <= hi, "inconsistent")
    return (lo, hi), n, cost, (min(n, m + 1) + 1) * min(n, m + 1)


def evaluate(model, query, budget=2048):
    """No partial interval on refusal. Budget counts candidate bases only."""
    try:
        require(type(budget) is int and 0 <= budget <= 2048, "capacity")
        roots, fixed, order = prepare(model, query)
        exact, n, bases, cells = oracle(model, query, roots, fixed, budget)
        outer, gates = propagate(model, query, roots, fixed, order)
        require(outer[0] <= exact[0] <= exact[1] <= outer[1], "unsound")
        return dict(status="OK", outer=outer, exact=exact, worlds=n,
                    bases=bases, matrix_cells=cells, gates=gates)
    except Refusal as exc:
        return dict(status="UNKNOWN", reason=str(exc))
    except (TypeError, ValueError, AttributeError, KeyError):
        return dict(status="UNKNOWN", reason="invalid")
