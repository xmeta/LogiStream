"""Error-bounded contrastive guidance in exact rational arithmetic (issue #59).

Every quantity here is a ``fractions.Fraction``. The functions state and apply
real-arithmetic theorems from docs/phase6-recurrent-research.md section 7:

* ``contrast_bound``: E_CD <= |1+w| E_R + |w| E_j for h_CD = (1+w) h_R - w h_j.
* ``w_cap``: the largest nonnegative w whose bound stays within tau, or
  ``None`` when the bound certifies no nonnegative w (E_R > tau).
* ``propagate``: E_r <= L_r E_(r-1) + eta_r, only for steps whose Lipschitz
  domain is declared proven and which have no unbounded route switch.
* ``head_logit_bound``: l_inf logit error of an affine head from a state l2
  error bound (max row 2-norm, rounded up to a rational).
* ``certified_argmax``: argmax agreement with the exact contrast reference
  when the approximate top logit beats every competitor by more than 2 eps.

These are statements about real arithmetic on exactly represented inputs.
They do not certify a floating-point execution: a float result is a sampled
residual unless a separate finite-precision bound is supplied (and then that
bound must be added to eta or eps by the caller). Agreement with the dense
contrast reference is not correctness of the selected candidate.
"""
from collections.abc import Mapping, Set
from dataclasses import dataclass
from fractions import Fraction
from math import isqrt
import numbers

CERTIFIED = 'CERTIFIED'
HEURISTIC = 'HEURISTIC'      # some assumption is not proven; no guarantee
UNCERTIFIED = 'UNCERTIFIED'  # the stated bound exists but certifies nothing


def q(x):
    """Exact rational of an int, Fraction or finite float; never bool/NaN/Inf/str.

    Floats are converted exactly (Fraction(0.1) is the binary value, not 1/10).
    """
    if isinstance(x, bool) or not isinstance(x, numbers.Real):
        raise ValueError('expected real number')
    if isinstance(x, numbers.Rational):
        return Fraction(x.numerator, x.denominator)
    f = float(x)
    if f != f or f in (float('inf'), float('-inf')):
        raise ValueError('nonfinite input')
    if f != x:
        raise ValueError('lossy conversion')
    return Fraction(f)


def nonneg(x):
    x = q(x)
    if x < 0:
        raise ValueError('expected nonnegative bound')
    return x


def vector(v):
    """Ordered finite vector. Unordered containers (set, dict) are rejected."""
    if isinstance(v, (str, bytes, Set, Mapping)) or not hasattr(v, '__iter__'):
        raise ValueError('expected ordered sequence')
    out = [q(x) for x in v]
    if not out:
        raise ValueError('empty vector')
    return out


def same_candidates(a, b):
    """Require identical candidate identifiers in identical order.

    The vector functions only reject a length mismatch; they cannot see a
    replaced or reordered candidate of equal length. Callers that compare
    logits across passes must check identity and order with this function.
    """
    if isinstance(a, (str, bytes, Set, Mapping)) or isinstance(b, (str, bytes, Set, Mapping)):
        raise ValueError('expected ordered candidate ids')
    a, b = tuple(a), tuple(b)
    if a != b or len(set(a)) != len(a):
        raise ValueError('candidate set or order changed')
    return a


def contrast(r, j, w):
    """Exact h_CD = (1+w) r - w j for equal-length vectors."""
    r, j, w = vector(r), vector(j), q(w)
    if len(r) != len(j):
        raise ValueError('length mismatch')
    return [(1 + w) * a - w * b for a, b in zip(r, j)]


def contrast_bound(e_r, e_j, w):
    """Real-arithmetic bound on ||h~_CD - h_CD|| in the norm of E_R and E_j.

    For w >= 0 this is (1+w) E_R + w E_j; for signed w the absolute
    coefficient magnitudes |1+w| and |w| are used (triangle inequality).
    """
    e_r, e_j, w = nonneg(e_r), nonneg(e_j), q(w)
    return abs(1 + w) * e_r + abs(w) * e_j


def w_cap(e_r, e_j, tau, w_max):
    """Largest certified w in [0, w_max] with contrast_bound <= tau, else None.

    E_R > tau: no nonnegative w is certified (returns None; the caller must
    recompute a better reference or use the checked direct path, never fall
    back to an uncapped heuristic). E_R = E_j = 0: only the policy cap applies.
    """
    e_r, e_j, tau, w_max = nonneg(e_r), nonneg(e_j), nonneg(tau), nonneg(w_max)
    if e_r > tau:
        return None
    if e_r + e_j == 0:
        return w_max
    return min(w_max, (tau - e_r) / (e_r + e_j))


@dataclass(frozen=True)
class Step:
    """One recurrent step r: E_r <= lipschitz * E_(r-1) + sum(eta).

    eta lists every local error part: approximation, rounding (only if a
    valid finite-precision bound), memory read (e.g. L_u E_S), external
    feedback. ``domain_proven`` must be True only when the Lipschitz constant
    holds on a domain proven to contain both the exact and approximate
    states. ``route_switch`` marks a discrete branch change; it needs its own
    treatment and is never covered by a Lipschitz bound here.
    """
    lipschitz: object
    eta: tuple = ()
    domain_proven: bool = False
    route_switch: bool = False


def propagate(e0, steps):
    """Return (status, bounds) with bounds[r] the bound after step r+1.

    The bounds are always computed, but status is CERTIFIED only when every
    step has a proven domain and no route switch; otherwise HEURISTIC.
    """
    e = nonneg(e0)
    status = CERTIFIED
    out = []
    for s in steps:
        if not isinstance(s, Step) or not isinstance(s.eta, (tuple, list)):
            raise ValueError('expected Step with a tuple of eta parts')
        if s.domain_proven is not True or s.route_switch is not False:
            status = HEURISTIC
        e = nonneg(s.lipschitz) * e + sum((nonneg(x) for x in s.eta), Fraction(0))
        out.append(e)
    return status, out


def sqrt_upper(x, digits=40):
    """Rational u >= sqrt(x), with u - sqrt(x) <= 10**-digits; exact if square."""
    x = nonneg(x)
    if isinstance(digits, bool) or not isinstance(digits, int) or digits < 0:
        raise ValueError('digits')
    if x == 0:
        return Fraction(0)
    n, d = x.numerator, x.denominator
    rn, rd = isqrt(n), isqrt(d)
    if rn * rn == n and rd * rd == d:
        return Fraction(rn, rd)
    scale = 10 ** digits
    # sqrt(n/d) = sqrt(n d) / d; ceil of scaled integer root gives an upper bound
    m = n * d * scale * scale
    root = isqrt(m)
    if root * root < m:
        root += 1
    u = Fraction(root, d * scale)
    if u * u < x:
        raise AssertionError('sqrt_upper underflow')
    return u


def head_logit_bound(weights, state_error, extra=0):
    """l_inf logit error bound of an affine head l = W h + b.

    |(W(h~-h))_i| <= ||W_i||_2 ||h~-h||_2 (Cauchy-Schwarz), so the bound is
    max_i ||W_i||_2 * E + extra, where extra must hold head-arithmetic and
    feature errors. The row norms are rounded up, never down.
    """
    rows = [vector(r) for r in weights]
    if not rows or len({len(r) for r in rows}) != 1:
        raise ValueError('head shape')
    row = max(sqrt_upper(sum(a * a for a in r)) for r in rows)
    return row * nonneg(state_error) + nonneg(extra)


def certified_argmax(logits, eps):
    """Index i if logits[i] exceeds every other logit by more than 2 eps.

    Given a uniform bound |l~_k - l_k| <= eps on the same candidate set, the
    exact reference argmax is then i. Returns None otherwise (ties, near
    ties, margin exactly 2 eps). With one candidate the answer is 0. The
    candidate set and order must be the reference's (see same_candidates);
    only a length mismatch is detectable from the logits alone.
    """
    l, eps = vector(logits), nonneg(eps)
    top = max(range(len(l)), key=lambda k: l[k])
    rest = [l[k] for k in range(len(l)) if k != top]
    if not rest or l[top] - max(rest) > 2 * eps:
        return top
    return None


def linf(a, b):
    a, b = vector(a), vector(b)
    if len(a) != len(b):
        raise ValueError('length mismatch')
    return max(abs(x - y) for x, y in zip(a, b))


def l1(a, b):
    a, b = vector(a), vector(b)
    if len(a) != len(b):
        raise ValueError('length mismatch')
    return sum(abs(x - y) for x, y in zip(a, b))
