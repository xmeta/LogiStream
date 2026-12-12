"""Conditional low-rank compression of retained recurrent states (issue #60).

Reference for docs/phase6-recurrent-research.md section 8 and the #60 row of
section 9. For R retained states h_r in Q^d, a mean mu and an orthonormal
d x k basis U,

    c_r = U^T (h_r - mu),   e_r = h_r - mu - U c_r = (I - U U^T)(h_r - mu),
    ||h_r - mu||_2^2 = ||c_r||_2^2 + ||e_r||_2^2       (U^T U = I),

and storing only mu, U and c_r discards e_r; E_r = ||e_r||_2 then enters the
#59 state error. Storage (scalars, ignoring metadata):

    raw = R d,   low-rank = d + d k + R k (+ d per exact endpoint),
    d + d k + R k < R d  <=>  k < d (R - 1) / (R + d).

Arithmetic labels:

* ``storage_*``, ``savings_*``, ``bytes_ratio`` and ``decide`` are exact
  integer / ``fractions.Fraction`` counts.
* ``encode`` and ``residual_sq`` are exact when mu, U and h are rational;
  ``cayley_basis`` builds exactly orthonormal rational bases, so the
  identities above are checked exactly on such bases.
* ``fit_basis`` uses a NumPy SVD (via subspace_core.top_basis). Its
  orthonormality and the Eckart-Young residual identity hold only up to an
  explicit tolerance; they are NUMERICAL, not certified. The a-posteriori
  error of the values actually stored (float mu, U, codes converted exactly)
  is still computed exactly by ``stored_error_sq``.

Nothing here is learning, a trained reconstruction (DLA), or a performance
claim; the exact proof kernel is never affected by reconstruction.
"""
from dataclasses import dataclass
from fractions import Fraction

import numpy as np

from logistream.core.certified_guidance import contrast_bound, nonneg, sqrt_upper, vector
from logistream.core.subspace_core import top_basis

NUMERICAL = 'NUMERICAL'   # floating-point check with an explicit tolerance
EXACT = 'EXACT'           # exact rational identity
PRIMARY_RATIO = Fraction(4, 5)


def count(x, minimum=0, name='count'):
    if isinstance(x, bool) or not isinstance(x, (int, np.integer)) or x < minimum:
        raise ValueError(name)
    return int(x)


def storage_scalars(d, R, k, endpoints=0, shared_basis=False):
    """Scalar counts: raw R d versus d + d k + R k + endpoints d.

    Conservative literal reading of section 8: codes are stored for all R
    states and exact endpoints are stored in addition. With shared_basis
    the request-local mu and U (d + d k) are reported as 'basis' and left
    out of 'lowrank' (amortization is reported separately, never in the
    primary ratio).
    """
    d, R, k, e = count(d, 1, 'd'), count(R, 1, 'R'), count(k, 0, 'k'), count(endpoints, 0, 'endpoints')
    if k > d:
        raise ValueError('rank exceeds dimension')
    if e > R:
        raise ValueError('more endpoints than states')
    basis = d + d * k
    codes = R * k + e * d
    return {'raw': R * d, 'basis': basis, 'codes': codes,
            'lowrank': codes if shared_basis else basis + codes}


def savings_threshold(d, R):
    """Exact Fraction t with: d + d k + R k < R d  <=>  k < t."""
    d, R = count(d, 1, 'd'), count(R, 1, 'R')
    return Fraction(d * (R - 1), R + d)


def saves(d, R, k):
    """Direct integer comparison (no metadata, no endpoints)."""
    s = storage_scalars(d, R, k)
    return s['lowrank'] < s['raw']


def stored_bytes(d, R, k, endpoints=0, metadata_bytes=0, scalar_bytes=8):
    s = storage_scalars(d, R, k, endpoints)
    sb, mb = count(scalar_bytes, 1, 'scalar_bytes'), count(metadata_bytes, 0, 'metadata_bytes')
    return {'raw': s['raw'] * sb, 'lowrank': s['lowrank'] * sb + mb}


def bytes_ratio(d, R, k, endpoints=0, metadata_bytes=0, scalar_bytes=8):
    """Primary #60 ratio: low-rank bytes (mu, U, codes, endpoints, metadata) / raw bytes.

    The raw denominator is R d scalars times scalar_bytes (section 9 writes
    R*d, a scalar count; bytes need the scalar width).
    """
    b = stored_bytes(d, R, k, endpoints, metadata_bytes, scalar_bytes)
    return Fraction(b['lowrank'], b['raw'])


def max_rank(d, R, endpoints=0, metadata_bytes=0, scalar_bytes=8, ratio=PRIMARY_RATIO):
    """Largest k with bytes_ratio < ratio, or None if even k = 0 fails."""
    ratio = nonneg(ratio)
    best = None
    for k in range(count(d, 1, 'd') + 1):
        if bytes_ratio(d, R, k, endpoints, metadata_bytes, scalar_bytes) < ratio:
            best = k
    return best


def states(h):
    """Nonempty list of equal-length rational state vectors."""
    if isinstance(h, np.ndarray):
        h = h.tolist()
    if isinstance(h, (str, bytes, dict, set, frozenset)) or not hasattr(h, '__iter__'):
        raise ValueError('expected ordered states')
    out = [vector(x) for x in h]
    if not out or len({len(x) for x in out}) != 1:
        raise ValueError('states shape')
    return out


def basis(u, d):
    """d x k basis given as k column vectors or a d x k array; k may be 0."""
    if isinstance(u, np.ndarray):
        if u.ndim != 2 or u.shape[0] != d:
            raise ValueError('basis shape')
        return [vector(col) for col in u.T.tolist()]
    cols = [vector(col) for col in u]
    if any(len(col) != d for col in cols) or len(cols) > d:
        raise ValueError('basis shape')
    return cols


def dot(a, b):
    return sum((x * y for x, y in zip(a, b)), Fraction(0))


def mean(h):
    h = states(h)
    return [sum(col, Fraction(0)) / len(h) for col in zip(*h)]


def is_orthonormal(cols):
    """Exact U^T U == I."""
    return all(dot(a, b) == (1 if i == j else 0)
               for i, a in enumerate(cols) for j, b in enumerate(cols))


def encode(h, mu, cols):
    """Exact codes c_r = U^T (h_r - mu) and residuals e_r = h_r - mu - U c_r."""
    h = states(h)
    mu = vector(mu)
    if len(mu) != len(h[0]):
        raise ValueError('mean length')
    cols = basis(cols, len(mu))
    codes, residuals = [], []
    for x in h:
        z = [a - b for a, b in zip(x, mu)]
        c = [dot(u, z) for u in cols]
        e = list(z)
        for ci, u in zip(c, cols):
            e = [a - ci * b for a, b in zip(e, u)]
        codes.append(c)
        residuals.append(e)
    return codes, residuals


def residual_sq(e):
    return dot(e, e)


def solve(a, b):
    """Exact Gauss-Jordan solve A X = B for square nonsingular rational A."""
    n = len(a)
    m = [list(r) + list(s) for r, s in zip(a, b)]
    for col in range(n):
        piv = next((r for r in range(col, n) if m[r][col] != 0), None)
        if piv is None:
            raise ValueError('singular matrix')
        m[col], m[piv] = m[piv], m[col]
        p = m[col][col]
        m[col] = [x / p for x in m[col]]
        for r in range(n):
            if r != col and m[r][col] != 0:
                f = m[r][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return [row[n:] for row in m]


def cayley_basis(skew, k):
    """First k columns of the rational orthogonal Q = (I + S)^-1 (I - S).

    S must be an exactly skew-symmetric rational matrix; I + S is then
    always nonsingular and Q^T Q = I holds exactly.
    """
    s = [vector(r) for r in skew]
    n = len(s)
    if n == 0 or any(len(r) != n for r in s) or any(s[i][j] != -s[j][i] for i in range(n) for j in range(n)):
        raise ValueError('expected skew-symmetric matrix')
    k = count(k, 0, 'k')
    if k > n:
        raise ValueError('rank exceeds dimension')
    eye = [[Fraction(int(i == j)) for j in range(n)] for i in range(n)]
    plus = [[eye[i][j] + s[i][j] for j in range(n)] for i in range(n)]
    minus = [[eye[i][j] - s[i][j] for j in range(n)] for i in range(n)]
    qm = solve(plus, minus)
    return [[qm[i][j] for i in range(n)] for j in range(k)]


def fit_basis(h, k, prefix=None, tol=1e-12):
    """NUMERICAL: float64 mean and rank-k basis fitted on h[:prefix] only.

    prefix makes the fit causal: states after the prefix are never read.
    Returns (mu, U, check) with check the measured orthonormality defect
    max|U^T U - I| against tol (a numerical check, not a certificate).
    """
    h = states(h)
    n = len(h) if prefix is None else count(prefix, 1, 'prefix')
    if n > len(h):
        raise ValueError('prefix longer than history')
    x = np.array([[float(v) for v in row] for row in h[:n]], dtype=np.float64)
    if not np.isfinite(x).all():
        raise ValueError('nonfinite state')
    mu = x.mean(axis=0)
    u = top_basis(x - mu, count(k, 0, 'k'))
    defect = float(np.max(np.abs(u.T @ u - np.eye(u.shape[1])))) if u.shape[1] else 0.
    if not defect <= tol:
        raise ValueError('numerical basis not orthonormal within tolerance')
    return mu, u, {'label': NUMERICAL, 'orthonormality_defect': defect, 'tol': tol}


def stored_error_sq(h, mu, u):
    """Exact ||h_r - (mu + U c_r)||^2 for the stored float64 mu, U and codes.

    Codes are rounded to float64 as they would be stored; reconstruction from
    the stored values is evaluated exactly. Valid for an exact reconstruction
    of those stored values; a float reconstruction adds its own rounding.
    """
    h = states(h)
    mu = np.asarray(mu, dtype=np.float64)
    u = np.asarray(u, dtype=np.float64)
    xf = np.array([[float(v) for v in row] for row in h])
    codes = (xf - mu) @ u
    fm = [Fraction(float(v)) for v in mu]
    cols = [[Fraction(float(v)) for v in col] for col in u.T]
    out = []
    for x, c in zip(h, codes):
        rec = list(fm)
        for ci, col in zip(c, cols):
            ci = Fraction(float(ci))
            rec = [a + ci * b for a, b in zip(rec, col)]
        out.append(residual_sq([a - b for a, b in zip(x, rec)]))
    return out


def contrast_state_bound(er_sq, ej_sq, w):
    """#59 bound on the l2 error of h_CD = (1+w) h_R - w h_j from compressed
    endpoints with squared residual norms er_sq, ej_sq (rational upper bound)."""
    return contrast_bound(sqrt_upper(nonneg(er_sq)), sqrt_upper(nonneg(ej_sq)), w)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reasons: tuple
    ratio: Fraction
    state_bound: Fraction


def decide(d, R, k, *, multiple_history_workload, contrast_residual_sq, w, tau,
           endpoints=0, metadata_bytes=0, scalar_bytes=8):
    """When compression is (not) allowed; every failing condition is listed.

    contrast_residual_sq = (||e_R||^2, ||e_j||^2) of the states the contrast
    actually reads (0 for an endpoint stored exactly). Conditions: a real
    workload that needs more than the two LoopCD states (R > 2), positive
    scalar savings, primary bytes ratio < 0.80, and the #59 state bound
    <= tau. Argmax agreement with full history is checked separately by the
    caller (certified_argmax) because it needs the candidate head.
    """
    reasons = []
    if multiple_history_workload is not True:
        reasons.append('no_multiple_history_workload')
    if count(R, 1, 'R') <= 2:
        reasons.append('R_at_most_2')
    s = storage_scalars(d, R, k, endpoints)
    if s['lowrank'] >= s['raw']:
        reasons.append('no_scalar_savings')
    ratio = bytes_ratio(d, R, k, endpoints, metadata_bytes, scalar_bytes)
    if ratio >= PRIMARY_RATIO:
        reasons.append('bytes_ratio_not_below_0.80')
    er_sq, ej_sq = contrast_residual_sq
    bound = contrast_state_bound(er_sq, ej_sq, w)
    if bound > nonneg(tau):
        reasons.append('state_bound_exceeds_tau')
    return Decision(not reasons, tuple(reasons), ratio, bound)
