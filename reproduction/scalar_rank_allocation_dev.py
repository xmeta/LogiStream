"""Tiny exact diagonal example with unequal dense-factor scalar costs.

Each rank of a d-by-d block costs 2*d+1 scalar entries: a column,
a singular value and a row. Assume equal-width entries and no sharing,
metadata, sparsity, or compression. This is not a real storage format.
"""
from itertools import product


def compare_scalar_allocations(a, b, cap):
    """Return every legal allocation and all total/worst residual minimizers.

    Two diagonals have 1..4 exact signed int entries of magnitude <=16.
    cap is an exact nonnegative integer up to the full factor scalar cost.
    Each row is ((r_a,r_b), scalar_count, (error_a^2,error_b^2), total, worst).
    The residual is the squared Frobenius error after keeping largest
    absolute diagonal entries. No Pareto or implementation decision is made.
    """
    for diagonal in (a, b):
        if type(diagonal) not in (list, tuple) or not 1 <= len(diagonal) <= 4:
            raise ValueError("1..4 diagonal entries required")
        if any(type(v) is not int or abs(v) > 16 for v in diagonal):
            raise ValueError("expected exact integer diagonal in [-16,16]")
    dims = (len(a), len(b))
    unit = tuple(2*d+1 for d in dims)
    full = sum(d*u for d,u in zip(dims, unit))
    if type(cap) is not int or not 0 <= cap <= full:
        raise ValueError("invalid scalar cap")
    squares = [sorted((v*v for v in diagonal), reverse=True) for diagonal in (a,b)]
    rows = []
    for ranks in product(*(range(d+1) for d in dims)):
        count = sum(r*u for r,u in zip(ranks,unit))
        if count <= cap:
            errors = tuple(sum(values[r:]) for values,r in zip(squares,ranks))
            rows.append((ranks,count,errors,sum(errors),max(errors)))
    total = min(row[3] for row in rows)
    worst = min(row[4] for row in rows)
    return dict(rows=tuple(rows),
                total_minimizers=tuple(row[0] for row in rows if row[3] == total),
                worst_minimizers=tuple(row[0] for row in rows if row[4] == worst))
