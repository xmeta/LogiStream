"""Exact rational comparison of the #91 illustrative period-cost model.

No workload prediction, execution, route selection, or performance claim.
"""
from fractions import Fraction


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError("nonnegative integer count required")
    return value


def _cost(value):
    if type(value) not in (int, Fraction) or value < 0:
        raise ValueError("nonnegative exact rational cost required")
    return Fraction(value)


def period_cost(queries, invalidations, derive, lookup, recompute, initial, overhead):
    """Return lazy cost, eager cost, and whether eager is strictly cheaper.

    Costs are supplied for one common period and in a common unit. Overhead
    is the total additional eager cost in that period, not a per-query rate.
    The Boolean is numerical only; it does not choose a real route.
    """
    q, u = _count(queries), _count(invalidations)
    cd, ch, cr, c0, extra = map(_cost, (derive, lookup, recompute, initial, overhead))
    lazy = q*cd
    eager = c0+u*cr+q*ch+extra
    return lazy, eager, eager < lazy


def first_strict_win(invalidations, derive, lookup, recompute, initial, overhead):
    """Minimum integer Q for strict eager savings at fixed supplied costs.

    Return None if the per-query saving is nonpositive. This holds only
    while invalidation count and additional costs remain fixed as Q varies.
    """
    u = _count(invalidations)
    cd, ch, cr, c0, extra = map(_cost, (derive, lookup, recompute, initial, overhead))
    saving = cd-ch
    fixed = c0+u*cr+extra
    return None if saving <= 0 else fixed//saving+1
