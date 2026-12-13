"""Closed development fixture: predict the group fixed by its tick-1 report."""
from dataclasses import asdict, dataclass
from fractions import Fraction as F
from itertools import product
import json

from reproduction.source_calibration_dev import CELLS, COST, GroupRate, Scope, estimate, population

MODELS = ("stable-v1", "switch-v1")


@dataclass(frozen=True)
class Forecast:
    initial: GroupRate
    transition: str
    known: int
    valid: int
    lower: F
    estimate: F
    upper: F


def forecast(scope, positive, transition, known, valid, budget):
    """Reconstruct the original group internally. None means UNKNOWN."""
    if (type(scope) is not Scope or type(scope.source) is not str or type(scope.domain) is not str
            or type(scope.model) is not str or type(scope.tick) is not int or scope.tick != 1
            or type(transition) is not str or transition not in MODELS
            or type(known) is not int or known != 1 or type(valid) is not int or not 1 <= valid < 5
            or type(budget) is not int or budget < COST + valid - 1):
        return None
    initial = estimate(scope, positive, COST)
    if initial is None:
        return None
    steps = ((F(0), F(1)),) * 3
    if transition == "switch-v1":
        first = F(1, 4) if scope.domain == "rare" else F(0)
        steps = ((first, F(3, 4)), (F(1), F(0)), (F(1, 2), F(1, 2)))
    lo, point, hi = initial.lower, initial.estimate, initial.upper
    for a, b in steps[:valid - 1]:
        left, point, right = (a*(1-p) + b*p for p in (lo, point, hi))
        lo, hi = min(left, right), max(left, right)
    return Forecast(initial, transition, known, valid, lo, point, hi)


def _enumerate(start, domain, model, valid):
    # Direct count from both initial states; no interval recursion.
    weights = (start.denominator - start.numerator, start.numerator)
    total = yes = 0
    for state, tickets in product((False, True), product(range(4), repeat=valid-1)):
        weight = weights[state]
        for k, ticket in enumerate(tickets):
            if model == "stable-v1":
                continue
            if k == 0:
                state = ticket < 3 if state else (domain == "rare" and ticket == 0)
            elif k == 1:
                state = not state
            else:
                state = ticket % 2 == 0
        total += weight
        if state:
            yes += weight
    return F(yes, total)


def report():
    rows = []
    for i, (source, domain, *_) in enumerate(CELLS):
        for positive, model, valid in product((False, True), MODELS, range(1, 5)):
            args = (Scope(source, domain), positive, model, 1, valid)
            budget = COST + valid - 1
            result = forecast(*args, budget)
            if result is None or forecast(*args, budget-1) is not None:
                raise ValueError("budget discrepancy")
            base = result.initial
            values = sorted(_enumerate(x, domain, model, valid)
                            for x in (base.lower, base.estimate, base.upper))
            if values != [result.lower, result.estimate, result.upper]:
                raise ValueError("path discrepancy")
            group = [t for t, sign in population(i) if sign == positive]
            exact = _enumerate(F(sum(group), len(group)), domain, model, valid)
            rows.append(dict(**asdict(result), exact=exact,
                             covered=result.lower <= exact <= result.upper,
                             stale_covered=base.lower <= exact <= base.upper))
    return rows


if __name__ == "__main__":
    print(json.dumps(report(), default=str, indent=2))
