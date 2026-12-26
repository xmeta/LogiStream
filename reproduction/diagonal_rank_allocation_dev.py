"""Tiny two-block diagonal rank-allocation comparison for #120.

This enumerates residual squares at fixed equal rank units only.
No physical byte, learned-state, quality, dynamic allocation or adoption claim.
"""


def residuals(diagonal):
    """Squared Frobenius residual for retaining r largest absolute entries."""
    if type(diagonal) not in (list,tuple) or not 1<=len(diagonal)<=4:
        raise ValueError("one to four diagonal entries required")
    if any(type(x) is not int or abs(x)>16 for x in diagonal):
        raise ValueError("bounded exact integer diagonal required")
    squares = sorted((x*x for x in diagonal),reverse=True)
    return tuple(sum(squares[r:]) for r in range(len(squares)+1))


def compare_allocations(a,b,cap):
    """All rank pairs within cap, then strict nondominance in (total,worst).

    A row is ((rA,rB),(errorA^2,errorB^2),total,worst block error^2).
    Keep all equal-objective ties; the two minimizer sets use one objective
    each, independently of the other objective. Rank units are an illustrative
    equal integer count, not a memory or compute measurement.
    """
    aa,bb = residuals(a),residuals(b)
    if type(cap) is not int or not 0<=cap<=len(aa)+len(bb)-2:
        raise ValueError("rank cap out of range")
    rows = tuple(((ra,rb),(ea,eb),ea+eb,max(ea,eb))
                 for ra,ea in enumerate(aa) for rb,eb in enumerate(bb)
                 if ra+rb<=cap)
    total = min(r[2] for r in rows)
    worst = min(r[3] for r in rows)
    frontier = tuple(r for r in rows if not any(
        p[2]<=r[2] and p[3]<=r[3] and (p[2]<r[2] or p[3]<r[3])
        for p in rows
    ))
    return dict(rows=rows, frontier=frontier,
                total_minimizers=tuple(r[0] for r in rows if r[2]==total),
                worst_minimizers=tuple(r[0] for r in rows if r[3]==worst))
