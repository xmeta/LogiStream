"""Opt-in #72 exact mutual independence check for a single explicit finite law."""
from dataclasses import dataclass
from fractions import Fraction
from math import prod

from reproduction.dependent_bounds import Model, ONE, ZERO, Refusal, interval, prepare, require


@dataclass(frozen=True)
class Law:
    # Instance binding is deliberately local. No cross-snapshot deserialization.
    model: Model
    columns: tuple
    rows: tuple  # ((bool, ...), Fraction) per assignment, including zero mass


def _table(model, roots, law):
    require(type(law) is Law and law.model is model, "unbound")
    ids = law.columns
    require(type(ids) is tuple and len(ids) == len(roots)
            and all(type(k) is str for k in ids) and set(ids) == set(roots), "columns")
    require(type(law.rows) is tuple)
    expected = 1 << len(ids)
    require(len(law.rows) <= expected, "capacity")
    require(len(law.rows) == expected, "incomplete")
    cells = {}
    for row in law.rows:
        require(type(row) is tuple and len(row) == 2)
        bits, mass = row
        require(type(bits) is tuple and len(bits) == len(ids)
                and all(type(v) is bool for v in bits) and bits not in cells, "assignment")
        require(type(mass) is Fraction)
        interval((mass, mass))
        cells[bits] = mass
    # Distinct assignments in a Boolean cube of exactly this size are exhaustive.
    require(sum(cells.values(), ZERO) == ONE, "normalization")
    return [(dict(zip(ids, bits)), p) for bits, p in cells.items()]


def checked_count(model, query, law):
    """Count only inside this supplied distribution, not over its credal set."""
    try:
        roots, fixed, _, pairs = prepare(model, query)
        rows = _table(model, roots, law)
        marginals = {}
        for key, (lo, hi) in roots.items():
            p = sum((mass for w, mass in rows if w[key]), ZERO)
            require(lo <= p <= hi, "marginal")
            marginals[key] = p
        for (a, b), (lo, hi) in pairs.items():
            p = sum((mass for w, mass in rows if w[a] and w[b]), ZERO)
            require(lo <= p <= hi, "joint")
        for w, mass in rows:
            w.update(fixed)
            require(not mass or all(not w[a] or w[b] for a, b in model.implies), "implication")

        # Check every cell before using any product weight for inference.
        weights = []
        for w, mass in rows:
            weight = prod((p if w[key] else ONE - p for key, p in marginals.items()), start=ONE)
            require(weight == mass, "not_independent")
            weights.append(weight)
        total = ZERO
        for (w, _), weight in zip(rows, weights, strict=True):
            for name, op, args in model.gates:
                w[name] = (all if op == "and" else any)(w[arg] for arg in args)
            if w[query]:
                total += weight
        return dict(status="OK", scope="supplied_law_only", query=query, probability=total,
                    marginals=marginals, cells=len(weights))
    except Refusal as exc:
        return dict(status="UNKNOWN", reason=str(exc))
    except (TypeError, ValueError, KeyError, AttributeError):
        return dict(status="UNKNOWN", reason="invalid")
