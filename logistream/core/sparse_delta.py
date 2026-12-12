"""Cached-effective delta-sparse affine projection in exact rational arithmetic (issue #58).

Reference for docs/phase6-recurrent-research.md section 6. Every decision
quantity is a ``fractions.Fraction``. The projection is y = W x + b with a
cached effective input c and cached value y = W c + b. For the current
actual input x the delta is d = x - c (never x - x_previous_actual) and a
deterministic binary channel mask M gives

    c_new = c + M d,   y_new = y + W M d,
    W x + b - y_new = W (I - M) d                      (exact identity)
    ||W x + b - y_new||_2 <= ||W||_2 ||(I - M) d||_2   (stated bound).

The identity, and hence the bound, needs exact arithmetic and exact cache
consistency (y = W c + b). A cache arithmetic error bound e_cache, when
there is one, is added separately by the caller.

||W||_2 is irrational in general, so it is replaced by certified rational
upper bounds (``NormBounds``):

* ``spectral``: s2 >= ||W||_2^2, found numerically (NumPy) but accepted only
  after an exact rational check that s2 I - W^T W is positive semidefinite;
  otherwise the Frobenius value is used. The search is numerical, the
  accepted value is certified.
* ``frobenius``: ||W||_F^2 (exact), the cheap safe bound of section 6.
* ``columns``: sum_i |r_i| ||W_:,i||_2 over unmasked channels (triangle
  bound; column norms rounded up).

Mask rules: threshold (recompute channel i iff |d_i| > theta, strict, so
theta = 0 recomputes every changed channel), top-k by |d_i| with ties broken
by the lowest index, and fixed index sets.

Across recurrent steps the projection residual is one eta_r part of #59's
E_r <= L_r E_(r-1) + eta_r (``certified_guidance.propagate``). When the
projection input is the approximate state itself, L_r must include
||W||_2 (times the downstream Lipschitz constant): the stated bound measures
deviation from the dense projection of the *actual* input, not from the
exact trajectory. ``refresh_rule`` is the conservative refresh-vs-reuse rule:
a dense projection refresh removes this step's projection residual but not
the propagated error L_r E_(r-1); when even that exceeds the budget only a
dense replay of the trajectory from an exact state restores the budget.

These are real-arithmetic statements on exactly represented inputs, not a
finite-precision certificate for a float execution, and they say nothing
about wall time (the #58 primary metric).
"""
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction

import numpy as np

from logistream.core.certified_guidance import nonneg, q, sqrt_upper, vector

REUSE = 'reuse'        # sparse projection; accumulated bound within budget
REFRESH = 'refresh'    # dense projection of the current input; cache reset
REPLAY = 'replay'      # dense trajectory recomputation from an exact state
METHODS = ('spectral', 'frobenius', 'columns', 'best')


def matrix(a):
    """Nonempty rectangular rational matrix as a tuple of row tuples."""
    if isinstance(a, np.ndarray):
        a = a.tolist()
    rows = [tuple(vector(r)) for r in vector_rows(a)]
    if len({len(r) for r in rows}) != 1:
        raise ValueError('ragged matrix')
    return tuple(rows)


def vector_rows(a):
    if isinstance(a, (str, bytes, dict, set, frozenset)) or not hasattr(a, '__iter__'):
        raise ValueError('expected ordered rows')
    rows = list(a)
    if not rows:
        raise ValueError('empty matrix')
    return rows


def matvec(w, v):
    return [sum((a * b for a, b in zip(row, v)), Fraction(0)) for row in w]


def sqnorm(v):
    return sum((x * x for x in v), Fraction(0))


def columns(w):
    return [[row[i] for row in w] for i in range(len(w[0]))]


def is_psd(a):
    """Exact positive-semidefiniteness test of a symmetric rational matrix.

    Symmetric Gaussian elimination without pivoting: a negative pivot fails;
    a zero pivot requires the rest of its row to be zero (true for PSD).
    """
    a = [list(r) for r in a]
    n = len(a)
    if any(len(r) != n for r in a) or any(a[i][j] != a[j][i] for i in range(n) for j in range(i)):
        raise ValueError('expected symmetric square matrix')
    for k in range(n):
        p = a[k][k]
        if p < 0:
            return False
        if p == 0:
            if any(a[k][j] != 0 for j in range(k + 1, n)):
                return False
            continue
        for i in range(k + 1, n):
            f = a[i][k] / p
            if f:
                for j in range(k + 1, n):
                    a[i][j] -= f * a[k][j]
    return True


def gram(w):
    """W^T W or W W^T, whichever is smaller (same nonzero spectrum)."""
    if len(w) < len(w[0]):
        rows = w
    else:
        rows = columns(w)
    return [[sum((x * y for x, y in zip(r, s)), Fraction(0)) for s in rows] for r in rows]


def spectral_sq_upper(w, tries=6):
    """Return (s2, how): certified rational s2 >= ||W||_2^2.

    how is 'psd_certified' when a numerically found candidate passed the exact
    PSD check of s2 I - G; 'frobenius_not_larger' when ||W||_F^2 is already
    no larger than the candidate (e.g. rank one); else 'frobenius_fallback'.
    ||W||_F^2 is always an upper bound (the trace bounds the largest eigenvalue).
    """
    w = matrix(w)
    g = gram(w)
    frob = sum((g[i][i] for i in range(len(g))), Fraction(0))
    if frob == 0:
        return Fraction(0), 'psd_certified'
    try:
        with np.errstate(over='raise', invalid='raise'):
            sigma = float(np.linalg.norm(np.array([[float(x) for x in r] for r in w]), 2))
        if not np.isfinite(sigma):
            raise FloatingPointError
    except (FloatingPointError, OverflowError, np.linalg.LinAlgError):
        return frob, 'frobenius_fallback'
    cand = Fraction(sigma * sigma).limit_denominator(10 ** 9)
    slack = Fraction(0)
    for t in range(tries):
        s2 = cand * (1 + slack) + slack * frob
        if s2 >= frob:
            return frob, 'frobenius_not_larger'
        if is_psd([[(s2 if i == j else 0) - g[i][j] for j in range(len(g))] for i in range(len(g))]):
            return s2, 'psd_certified'
        slack = Fraction(1, 10 ** (12 - 2 * t))
    return frob, 'frobenius_fallback'


@dataclass(frozen=True)
class NormBounds:
    """Certified rational norm data of one fixed W (recomputed on any change)."""
    spectral_sq: Fraction
    spectral_how: str
    frobenius_sq: Fraction
    column_upper: tuple

    @classmethod
    def of(cls, w):
        w = matrix(w)
        s2, how = spectral_sq_upper(w)
        cols = tuple(sqrt_upper(sqnorm(c)) for c in columns(w))
        return cls(s2, how, sum((sqnorm(r) for r in w), Fraction(0)), cols)

    def lipschitz(self):
        """Rational upper bound of ||W||_2."""
        return sqrt_upper(self.spectral_sq)

    def residual(self, r, method='best'):
        """Rational upper bound of ||W r||_2 for a residual vector r."""
        r = vector(r)
        if len(r) != len(self.column_upper):
            raise ValueError('length mismatch')
        if method not in METHODS:
            raise ValueError('method')
        n2 = sqnorm(r)
        out = {
            'spectral': sqrt_upper(self.spectral_sq * n2),
            'frobenius': sqrt_upper(self.frobenius_sq * n2),
            'columns': sum((abs(x) * u for x, u in zip(r, self.column_upper)), Fraction(0)),
        }
        return min(out.values()) if method == 'best' else out[method]


def threshold_mask(d, theta):
    """M_i = 1 iff |d_i| > theta (strict). theta = 0 selects every changed channel."""
    d, theta = vector(d), nonneg(theta)
    return tuple(abs(x) > theta for x in d)


def topk_mask(d, k):
    """The k channels of largest |d_i|; ties broken by the lowest index."""
    d = vector(d)
    if isinstance(k, bool) or not isinstance(k, int) or not 0 <= k <= len(d):
        raise ValueError('k')
    keep = set(sorted(range(len(d)), key=lambda i: (-abs(d[i]), i))[:k])
    return tuple(i in keep for i in range(len(d)))


def fixed_mask(n, indices):
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError('n')
    idx = tuple(indices)
    if any(isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < n for i in idx):
        raise ValueError('index')
    return tuple(i in idx for i in range(n))


def check_mask(mask, n):
    mask = tuple(mask)
    if len(mask) != n or any(m is not True and m is not False for m in mask):
        raise ValueError('mask must be n booleans')
    return mask


def sparse_update(w, c, y, x, mask):
    """Return (c_new, y_new, residual, counts) for d = x - c and mask M.

    residual is (I - M) d, so W x + b - y_new = W residual when y = W c + b.
    counts: channels scanned and selected, multiply-adds and cache writes.
    """
    w, c, y, x = matrix(w), vector(c), vector(y), vector(x)
    n, m = len(w[0]), len(w)
    if len(c) != n or len(x) != n or len(y) != m:
        raise ValueError('shape')
    mask = check_mask(mask, n)
    d = [a - b for a, b in zip(x, c)]
    sel = [i for i in range(n) if mask[i]]
    c_new = [c[i] + d[i] if mask[i] else c[i] for i in range(n)]
    y_new = [y[r] + sum((w[r][i] * d[i] for i in sel), Fraction(0)) for r in range(m)]
    residual = [Fraction(0) if mask[i] else d[i] for i in range(n)]
    counts = Counter(scanned=n, selected=len(sel), mac=m * len(sel),
                     cache_writes=(len(sel) + m) if sel else 0)
    return c_new, y_new, residual, counts


@dataclass(frozen=True)
class Context:
    """Everything the cache depends on; any change invalidates it.

    weights and bias are compared exactly (no fingerprint collisions);
    dtype, basis, request and snapshot are caller identifiers.
    """
    weights: tuple
    bias: tuple
    dtype: str = 'rational'
    basis: object = None
    request: object = None
    snapshot: object = None

    @classmethod
    def make(cls, weights, bias, **ids):
        w, b = matrix(weights), tuple(vector(bias))
        if len(b) != len(w):
            raise ValueError('bias length')
        return cls(w, b, **ids)


class DeltaProjection:
    """Cached-effective sparse projection with invalidation and cost counts.

    ``project`` returns (y, eta, mode): eta is a rational upper bound of
    ||W x + b - y||_2 in exact arithmetic (0 for a dense evaluation) and
    mode is 'dense' or 'sparse'. The first call, a changed context, or
    ``force_dense`` evaluates densely and resets the cache to (x, W x + b).
    """

    def __init__(self, method='best'):
        if method not in METHODS:
            raise ValueError('method')
        self.method = method
        self.context = self.norms = self.c = self.y = None
        self.counts = Counter()

    def invalidate(self):
        if self.c is not None:
            self.counts['invalidations'] += 1
        self.c = self.y = None

    def dense(self, x):
        w, b = self.context.weights, self.context.bias
        self.c = list(x)
        self.y = [v + bb for v, bb in zip(matvec(w, x), b)]
        self.counts.update(dense_refresh=1, mac=len(w) * len(w[0]),
                           cache_writes=len(w[0]) + len(w))
        return list(self.y), Fraction(0), 'dense'

    def project(self, x, context, mask_rule, force_dense=False):
        if not isinstance(context, Context):
            raise ValueError('expected Context')
        x = vector(x)
        if len(x) != len(context.weights[0]):
            raise ValueError('input length')
        if context != self.context:
            self.invalidate()
            self.context, self.norms = context, NormBounds.of(context.weights)
            self.counts['norm_precomputations'] += 1
        if self.c is None or force_dense:
            return self.dense(x)
        d = [a - b for a, b in zip(x, self.c)]
        mask = check_mask(mask_rule(d), len(d))
        self.c, self.y, residual, counts = sparse_update(context.weights, self.c, self.y, x, mask)
        self.counts.update(counts)
        eta = self.norms.residual(residual, self.method)
        self.counts['bound_evals'] += 1
        return list(self.y), eta, 'sparse'


def refresh_rule(e_prev, lipschitz, eta_sparse, tau, extra=0):
    """Conservative refresh-vs-reuse decision for one recurrent step.

    Returns (action, bound) with bound the certified E_r for that action:

    * REUSE   if L E_prev + eta_sparse + extra <= tau;
    * REFRESH if the sparse bound is unavailable (None) or above tau but
      L E_prev + extra <= tau (a dense projection removes eta_sparse only);
    * REPLAY  otherwise, with bound 0: the caller must recompute the
      trajectory densely from an exact state (or take the checked direct
      path). A refresh never resets the propagated error to zero.

    extra holds every other eta part (e_cache, memory reads, feedback).
    """
    e_prev, lipschitz, tau, extra = nonneg(e_prev), nonneg(lipschitz), nonneg(tau), nonneg(extra)
    carried = lipschitz * e_prev + extra
    if eta_sparse is not None:
        bound = carried + nonneg(eta_sparse)
        if bound <= tau:
            return REUSE, bound
    if carried <= tau:
        return REFRESH, carried
    return REPLAY, Fraction(0)


def l2_upper(a, b):
    """Rational upper bound of ||a - b||_2 (exact when the square is a rational square)."""
    a, b = vector(a), vector(b)
    if len(a) != len(b):
        raise ValueError('length mismatch')
    return sqrt_upper(sqnorm([x - y for x, y in zip(a, b)]))


__all__ = ['REUSE', 'REFRESH', 'REPLAY', 'Context', 'DeltaProjection', 'NormBounds',
           'check_mask', 'fixed_mask', 'gram', 'is_psd', 'l2_upper', 'matrix', 'matvec',
           'q', 'refresh_rule', 'sparse_update', 'spectral_sq_upper', 'sqnorm',
           'threshold_mask', 'topk_mask']
