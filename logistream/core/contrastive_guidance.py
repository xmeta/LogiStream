"""Contrastive ordering scores for recurrent candidate logits (issue #55).

Pure score transforms; they only reorder legal candidates. A contrast score
is never an acceptance test, and every route here is HEURISTIC: no error
bound certifies it (see certified_guidance for the exact-arithmetic caps).

    contrast(l_R, l_j, w)  = l_R + w (l_R - l_j),  w >= 0 finite
    w_margin(l_R, ...)     = w_max * max(0, 1 - margin / m_0)

R=1 or w=0 must use the base scores unchanged; ``contrast`` returns the
same list object values for w=0 so the route is exactly the base route.
"""
import math
import numbers

HEURISTIC = 'HEURISTIC'


def _finite(x, name):
    if isinstance(x, bool) or not isinstance(x, numbers.Real) or not math.isfinite(x):
        raise ValueError(f'{name} must be a finite real')
    return float(x)


def _vector(v, name):
    if type(v) not in (list, tuple) or not v:
        raise ValueError(f'{name} must be a nonempty list or tuple')
    return [_finite(x, name) for x in v]


def contrast(late, early, w):
    """Aligned by candidate index: late[i] and early[i] score the same legal ID."""
    w = _finite(w, 'w')
    if w < 0:
        raise ValueError('w must be nonnegative')
    late = _vector(late, 'late')
    if w == 0:
        return late
    early = _vector(early, 'early')
    if len(early) != len(late):
        raise ValueError('candidate sets differ')
    out = [a + w * (a - b) for a, b in zip(late, early)]
    if not all(math.isfinite(x) for x in out):
        raise ValueError('nonfinite contrast')
    return out


def margin(scores):
    s = sorted(_vector(scores, 'scores'), reverse=True)
    return math.inf if len(s) == 1 else s[0] - s[1]


def w_margin(late, w_max, m0):
    """Contrast only when the late pass is undecided (small top-1 margin)."""
    w_max, m0 = _finite(w_max, 'w_max'), _finite(m0, 'm0')
    if w_max < 0 or m0 <= 0:
        raise ValueError('need w_max >= 0 and m0 > 0')
    m = margin(late)
    return 0.0 if math.isinf(m) else w_max * max(0.0, 1.0 - m / m0)


def check_depths(depth, j):
    if type(depth) is not int or type(j) is not int or not 1 <= j < depth:
        raise ValueError('need integers 1 <= j < R')
