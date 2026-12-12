"""Decoupled erase/write memory in exact rational arithmetic (issue #57).

Exact reference for the scalar rule of docs/phase6-recurrent-research.md
section 5. The state S is d_v by d_k, keys k are length d_k, values v are
length d_v and alpha, e, w are finite nonnegative scalars:

    A_t = alpha_t I - e_t k_t k_t^T          (d_k by d_k, symmetric)
    B_t = w_t v_t k_t^T                      (d_v by d_k)
    S_t = S_(t-1) A_t + B_t                  (state multiplied on the right)

With e = w = beta this is ``transition_core.replay``:
a s + b (v - s k) k^T = s (a I - b k k^T) + b v k^T.

Every quantity is a ``fractions.Fraction``; inputs go through
``certified_guidance.q`` (int, Fraction or finite float converted exactly;
bool, complex, NaN, Inf and strings are rejected). Norms are irrational in
general, so every norm inequality is decided on squares with ``sqrt_le``.

These are statements about real arithmetic on exactly represented inputs.
They do not certify a floating-point execution, they are not a retrieval
accuracy result, and no gate is learned here: gate values (the sigmoid
outputs of section 5) are supplied by the caller.
"""
from collections.abc import Mapping, Set
from fractions import Fraction

from logistream.core.certified_guidance import nonneg, vector
from logistream.core.numeric_contract import checked_index, integer_parameter

ZERO, ONE = Fraction(0), Fraction(1)


# ----------------------------------------------------------------- inputs

def matrix(m, rows=None, cols=None):
    """Rectangular nonempty exact matrix; optional required shape."""
    if isinstance(m, (str, bytes, Set, Mapping)) or not hasattr(m, '__iter__'):
        raise ValueError('expected ordered sequence of rows')
    out = [vector(r) for r in m]
    if not out or len({len(r) for r in out}) != 1:
        raise ValueError('matrix shape')
    if (rows is not None and len(out) != rows) or (cols is not None and len(out[0]) != cols):
        raise ValueError('matrix shape')
    return out


def gate(x):
    """Finite nonnegative scalar gate (alpha, e or w)."""
    return nonneg(x)


def unit_gate(x):
    """Gate restricted to [0, 1] (a sigmoid output or its limit)."""
    x = nonneg(x)
    if x > 1:
        raise ValueError('expected gate in [0, 1]')
    return x


def event(alpha, e, w, k, v):
    """Validated event tuple (alpha, e, w, k, v)."""
    return gate(alpha), gate(e), gate(w), vector(k), vector(v)


def events_input(events, d_k=None, d_v=None):
    """Validate an ordered event sequence with consistent key/value widths."""
    if isinstance(events, (str, bytes, Set, Mapping)) or not hasattr(events, '__iter__'):
        raise ValueError('expected ordered sequence of events')
    out = []
    for ev in events:
        if isinstance(ev, (str, bytes, Set, Mapping)) or not hasattr(ev, '__len__') or len(ev) != 5:
            raise ValueError('event must be (alpha, e, w, k, v)')
        a, e, w, k, v = event(*ev)
        if d_k is None:
            d_k, d_v = len(k), len(v)
        if len(k) != d_k or len(v) != d_v:
            raise ValueError('event shape')
        out.append((a, e, w, k, v))
    return out


# --------------------------------------------------------- linear algebra

def dot(a, b):
    return sum((x * y for x, y in zip(a, b, strict=True)), ZERO)


def sq_norm(a):
    return dot(a, a)


def frob_sq(m):
    return sum((sq_norm(r) for r in m), ZERO)


def outer(a, b):
    return [[x * y for y in b] for x in a]


def matmul(a, b):
    cols = list(zip(*b))
    if len(a[0]) != len(b):
        raise ValueError('matmul shape')
    return [[dot(r, c) for c in cols] for r in a]


def matvec(a, x):
    return [dot(r, x) for r in a]


def madd(a, b):
    if len(a) != len(b) or len(a[0]) != len(b[0]):
        raise ValueError('add shape')
    return [[x + y for x, y in zip(r, s)] for r, s in zip(a, b)]


def eye(n, c=ONE):
    return [[c if i == j else ZERO for j in range(n)] for i in range(n)]


def zeros(r, c):
    return [[ZERO] * c for _ in range(r)]


# --------------------------------------------------------------- the rule

def transition(alpha, e, w, k, v):
    """Exact (A_t, B_t) = (alpha I - e k k^T, w v k^T)."""
    alpha, e, w, k, v = event(alpha, e, w, k, v)
    a = [[(alpha if i == j else ZERO) - e * k[i] * k[j] for j in range(len(k))]
         for i in range(len(k))]
    return a, outer([w * x for x in v], k)


def step(state, alpha, e, w, k, v):
    """S_t = S_(t-1) A_t + B_t for a d_v by d_k state."""
    alpha, e, w, k, v = event(alpha, e, w, k, v)
    s = matrix(state, len(v), len(k))
    a, b = transition(alpha, e, w, k, v)
    return madd(matmul(s, a), b)


def replay(state, events):
    """Direct replay (the oracle); returns the list of states S_1..S_n."""
    s = matrix(state)
    out = []
    for ev in events_input(events, len(s[0]), len(s)):
        s = step(s, *ev)
        out.append(s)
    return out


def key_readout(state, alpha, e, w, k, v):
    """(S_t k_t, closed form) with closed form (alpha - e||k||^2) S_(t-1) k + w ||k||^2 v."""
    alpha, e, w, k, v = event(alpha, e, w, k, v)
    s = matrix(state, len(v), len(k))
    kk = sq_norm(k)
    lhs = matvec(step(s, alpha, e, w, k, v), k)
    rhs = [(alpha - e * kk) * x + w * kk * y for x, y in zip(matvec(s, k), v)]
    return lhs, rhs


# ------------------------------------------------------------------ norms

def spectral_norm(alpha, e, k):
    """Section 5 closed form of ||alpha I - e k k^T||_2 (an exact rational).

    A is symmetric with eigenvalue alpha - e||k||^2 on span(k) and, for
    d_k >= 2, alpha on k-perp. d_k = 1 has only the parallel eigenvalue;
    k = 0 gives A = alpha I (both branches then return |alpha|).
    """
    alpha, e, k = gate(alpha), gate(e), vector(k)
    par = abs(alpha - e * sq_norm(k))
    return par if len(k) == 1 else max(abs(alpha), par)


def nonexpansive(alpha, e, k):
    """Section 5 condition 0 <= alpha <= 1 and 0 <= e ||k||^2 <= 2 alpha."""
    alpha, e, k = gate(alpha), gate(e), vector(k)
    return alpha <= 1 and e * sq_norm(k) <= 2 * alpha


def perp_basis(k):
    """Exact (unnormalized) rational basis of k-perp; d_k - 1 vectors for k != 0."""
    k = vector(k)
    basis = [k] if sq_norm(k) else []
    for i in range(len(k)):
        u = [ONE if j == i else ZERO for j in range(len(k))]
        for b in basis:
            c = dot(u, b) / sq_norm(b)
            u = [x - c * y for x, y in zip(u, b)]
        if sq_norm(u):
            basis.append(u)
    return basis[1:] if sq_norm(k) else basis


def sqrt_le(p, a, x, b, y):
    """Exactly decide sqrt(p) <= a sqrt(x) + b sqrt(y) for nonnegative rationals."""
    p, a, x, b, y = (nonneg(t) for t in (p, a, x, b, y))
    d = p - a * a * x - b * b * y
    return d <= 0 or d * d <= 4 * a * a * b * b * x * y


def sqrt_eq(p, a, x, b, y):
    """Exactly decide sqrt(p) == a sqrt(x) + b sqrt(y) for nonnegative rationals."""
    p, a, x, b, y = (nonneg(t) for t in (p, a, x, b, y))
    d = p - a * a * x - b * b * y
    return d >= 0 and d * d == 4 * a * a * b * b * x * y


def injection_sq(w, v, k):
    """(w ||v|| ||k||)^2 = ||B_t||_F^2."""
    w, v, k = gate(w), vector(v), vector(k)
    return w * w * sq_norm(v) * sq_norm(k)


def step_bound_holds(prev, new, lipschitz, w, v, k):
    """||S_t||_F <= L ||S_(t-1)||_F + w ||v|| ||k||, decided exactly.

    L = alpha_t is the section 5 statement (valid when ``nonexpansive``);
    L = spectral_norm(...) is the general form that needs no gate condition.
    """
    return sqrt_le(frob_sq(matrix(new)), nonneg(lipschitz), frob_sq(matrix(prev)),
                   ONE, injection_sq(w, v, k))


def geometric_term(rho, c, t):
    """Additive term of the section 5 bound after t steps.

    C (1 - rho^t) / (1 - rho) for rho < 1 and its limit C t for rho = 1.
    """
    rho, c, t = nonneg(rho), nonneg(c), integer_parameter(t)
    if rho > 1:
        raise ValueError('geometric bound needs rho <= 1')
    return c * t if rho == 1 else c * (1 - rho ** t) / (1 - rho)


def geometric_bound_holds(s0, st, rho, c, t):
    """||S_t||_F <= rho^t ||S_0||_F + geometric_term(rho, C, t), decided exactly."""
    g = geometric_term(rho, c, t)
    return sqrt_le(frob_sq(matrix(st)), nonneg(rho) ** t, frob_sq(matrix(s0)), ONE, g * g)


# ------------------------------------------------------------ composition

def identity(d_k, d_v):
    """Neutral summary (I, 0)."""
    d_k, d_v = integer_parameter(d_k, 1), integer_parameter(d_v, 1)
    return eye(d_k), zeros(d_v, d_k)


def summary_input(summary):
    if not isinstance(summary, tuple) or len(summary) != 2:
        raise ValueError('summary must be (A, B)')
    a = matrix(summary[0])
    if len(a) != len(a[0]):
        raise ValueError('summary shape')
    return a, matrix(summary[1], None, len(a))


def compose(left, right):
    """(A, B) star (C, D) = (A C, B C + D): left happens first."""
    (a, b), (c, d) = summary_input(left), summary_input(right)
    if len(a) != len(c) or len(b) != len(d):
        raise ValueError('summary shape')
    return matmul(a, c), madd(matmul(b, c), d)


def apply(summary, state):
    a, b = summary_input(summary)
    return madd(matmul(matrix(state, len(b), len(a)), a), b)


def summarize(events, d_k, d_v):
    """Left fold of transitions in chronological order."""
    out = identity(d_k, d_v)
    for ev in events_input(events, d_k, d_v):
        out = compose(out, transition(*ev))
    return out


def tree_summary(events, d_k, d_v):
    """Balanced (pairwise) fold; equals ``summarize`` by associativity."""
    nodes = [transition(*ev) for ev in events_input(events, d_k, d_v)] or [identity(d_k, d_v)]
    while len(nodes) > 1:
        nodes = [compose(nodes[i], nodes[i + 1]) if i + 1 < len(nodes) else nodes[i]
                 for i in range(0, len(nodes), 2)]
    return nodes[0]


# ------------------------------------------------------------------ gates

def bounded_erase(alpha, s, k, eps):
    """e_t = 2 alpha_t s / max(||k||^2, eps) with s a sigmoid value in [0, 1].

    Guarantees 0 <= e ||k||^2 <= 2 alpha for eps > 0. When ||k||^2 < eps the
    erase is weakened: e ||k||^2 = 2 alpha s ||k||^2 / eps < 2 alpha s.
    """
    alpha, s, k, eps = unit_gate(alpha), unit_gate(s), vector(k), nonneg(eps)
    if eps == 0:
        raise ValueError('eps must be positive')
    return 2 * alpha * s / max(sq_norm(k), eps)


def role_gates(alpha, s_erase, w, k, eps):
    """Layout (a) gates (alpha_t, e_t, w_t) from supplied sigmoid values."""
    return unit_gate(alpha), bounded_erase(alpha, s_erase, k, eps), unit_gate(w)


def tied_gates(alpha, s, k, eps):
    """Tied control (alpha_t, beta_t, beta_t) with e = w = beta."""
    beta = bounded_erase(alpha, s, k, eps)
    return unit_gate(alpha), beta, beta


def parameter_counts(n_roles, d_x):
    """Trainable gate parameters stated in section 5."""
    n, d = integer_parameter(n_roles, 1), integer_parameter(d_x, 1)
    return {'layout_a': 3 * n * (d + 1), 'tied': 2 * (d + 1), 'constant_per_role': 3 * n}


# ------------------------------------------------------------------ banks

def split_banks(state, n_roles):
    """Layout (b): column blocks S^(rho) of width d_k / |roles| (must divide)."""
    s, n = matrix(state), integer_parameter(n_roles, 1)
    if len(s[0]) % n:
        raise ValueError('d_k must be divisible by the number of roles')
    m = len(s[0]) // n
    return [[r[i * m:(i + 1) * m] for r in s] for i in range(n)]


def merge_banks(banks):
    if isinstance(banks, (str, bytes, Set, Mapping)) or not hasattr(banks, '__iter__'):
        raise ValueError('expected ordered banks')
    banks = [matrix(b) for b in banks]
    if not banks or len({(len(b), len(b[0])) for b in banks}) != 1:
        raise ValueError('bank shape')
    return [[x for b in banks for x in b[i]] for i in range(len(banks[0]))]


def bank_step(banks, role, alpha, e, w, k, v):
    """Update only bank ``role`` with a bank-width key; copy the others unchanged."""
    banks = split_banks(merge_banks(banks), len(banks))
    role = checked_index(role, len(banks))
    banks[role] = step(banks[role], alpha, e, w, k, v)
    return banks


def embedded_transition(n_roles, role, alpha, e, w, k, v):
    """(A, B) on the merged d_v by d_k state equivalent to ``bank_step``.

    A is block diagonal: identity on inactive banks (no decay there) and the
    bank's own alpha I - e k k^T on the active one. For |roles| >= 2,
    ||A||_2 = max(1, ||A_bank||_2), so a global alpha-contraction never holds.
    """
    n = integer_parameter(n_roles, 1)
    role = checked_index(role, n)
    a_bank, b_bank = transition(alpha, e, w, k, v)
    m, d_v = len(a_bank), len(b_bank)
    a, b = eye(n * m), zeros(d_v, n * m)
    for i in range(m):
        for j in range(m):
            a[role * m + i][role * m + j] = a_bank[i][j]
        for r in range(d_v):
            b[r][role * m + i] = b_bank[r][i]
    return a, b


def to_float(m):
    """Nearest float64 nested lists (for comparison with NumPy reference code)."""
    return [[float(x) for x in r] for r in matrix(m)]
