"""Calibrated stop rule and logical cost for adaptive recurrent depth (issue #56).

Frozen manifest: docs/phase6-stage-c.md sections 3-4. NumPy only.

The stop rule only decides how many shared-block loops produce the ordering
scores. It never accepts anything: VERIFIED still needs the checker and
NONDERIVED still needs saturation (guided_search). Label HEURISTIC.

    delta_r  = ||h_r - h_(r-1)||_F / (||h_r||_F + 1e-12)
    change_r = 0.5 * sum |softmax(l_r) - softmax(l_(r-1))|
    stop at the first r >= 2 with delta_r <= tau_d and change_r <= tau_c,
    or at r = cap unconditionally; a nonfinite delta or change is "not converged".
"""
import math

import numpy as np

HEURISTIC = 'HEURISTIC'
CAP = 16
EPS = 1e-12

# Manifest section 4: multiply-accumulate weights of stage_a_model.Recurrent (D = 32, hidden 64).
D = 32
W_EMBED = 10 * D            # per atom, once per query
W_LOOP = 3 * D * 64 + 64 * D  # 8192 per atom (update MLP) and per rule (message MLP)
W_HEAD = 2 * D              # per rule
W_CHECK_ATOM, W_CHECK_RULE = 3 * D, 3  # per stop check
W_FIRING = 1


def _array(x):
    return np.asarray(x, dtype=np.float64)


def delta(prev, cur):
    """Relative Frobenius change of the atom states; inf if anything is nonfinite."""
    prev, cur = _array(prev), _array(cur)
    if prev.shape != cur.shape:
        raise ValueError('state shapes differ')
    with np.errstate(all='ignore'):
        numerator, denominator = np.linalg.norm(cur - prev), np.linalg.norm(cur)
        if not (math.isfinite(numerator) and math.isfinite(denominator)):
            return math.inf
        v = float(numerator / (denominator + EPS))
    return v if math.isfinite(v) else math.inf


def softmax(l):
    l = _array(l)
    if not np.all(np.isfinite(l)):
        return None
    e = np.exp(l - l.max())
    return e / e.sum()


def change(prev, cur):
    """Total variation between rule softmaxes over the fixed rule set; inf if nonfinite."""
    prev, cur = _array(prev), _array(cur)
    if prev.shape != cur.shape or prev.ndim != 1 or prev.size == 0:
        raise ValueError('logits must be aligned nonempty vectors')
    p, q = softmax(prev), softmax(cur)
    if p is None or q is None:
        return math.inf
    v = float(0.5 * np.abs(q - p).sum())
    return v if math.isfinite(v) else math.inf


def _threshold(t, name):
    if isinstance(t, bool) or not isinstance(t, (int, float)) or math.isnan(t):
        raise ValueError(f'{name} must be a real number (inf allowed)')
    return float(t)


def converged(d, c, tau_d, tau_c):
    if not (math.isfinite(d) and math.isfinite(c)):
        return False
    return d <= tau_d and c <= tau_c


def adaptive(loops, tau_d, tau_c, cap=CAP):
    """Consume (h_r, l_r) for r = 1, 2, ... lazily and stop by the frozen rule.

    loops: iterable yielding the LayerNorm output h_r (a x D) and the head
    logits l_r of loop r. No loop past the stop depth is requested.
    Returns (r, l_r, trace) where trace lists (delta_r, change_r) for r >= 2.
    """
    tau_d, tau_c = _threshold(tau_d, 'tau_d'), _threshold(tau_c, 'tau_c')
    if type(cap) is not int or cap < 1:
        raise ValueError('cap must be a positive int')
    it, trace = iter(loops), []
    prev_h, prev_l = next(it)
    r = 1
    while r < cap:
        h, l = next(it)
        r += 1
        d, c = delta(prev_h, h), change(prev_l, l)
        trace.append((d, c))
        if converged(d, c, tau_d, tau_c):
            return r, l, trace
        prev_h, prev_l = h, l
    return r, prev_l, trace


def _size(a, n, firings):
    for v, name in ((a, 'a'), (n, 'n'), (firings, 'firings')):
        if type(v) is not int or v < 0:
            raise ValueError(f'{name} must be a nonnegative int')


def cost_fixed(a, n, firings, R=CAP):
    """fixed: embedding + R loops + one head + firings (manifest section 4)."""
    _size(a, n, firings)
    return W_EMBED * a + R * W_LOOP * (a + n) + W_HEAD * n + W_FIRING * firings


def cost_adaptive(a, n, r, firings):
    """adaptive at stop depth r: head every loop, a stop check for every r >= 2."""
    _size(a, n, firings)
    if type(r) is not int or not 1 <= r <= CAP:
        raise ValueError('r must be an int in 1..16')
    check = W_CHECK_ATOM * a + W_CHECK_RULE * n
    return W_EMBED * a + r * W_LOOP * (a + n) + r * W_HEAD * n + (r - 1) * check + W_FIRING * firings


def cost_deepening(a, n, loops, heads, firings):
    """Iterative deepening: one continued recurrent pass, a head and a search per stage."""
    _size(a, n, firings)
    if type(loops) is not int or type(heads) is not int or not 1 <= heads <= loops <= CAP:
        raise ValueError('need 1 <= heads <= loops <= 16')
    return W_EMBED * a + loops * W_LOOP * (a + n) + heads * W_HEAD * n + W_FIRING * firings


def stop_from_trace(trace, tau_d, tau_c, cap=CAP):
    """Stop depth from a precomputed trace [(delta_2, change_2), ...]; same rule as ``adaptive``.

    Used for calibration over a threshold grid, where every loop up to cap
    is computed once and the stop depth of each pair is read off the trace.
    """
    tau_d, tau_c = _threshold(tau_d, 'tau_d'), _threshold(tau_c, 'tau_c')
    if len(trace) != cap - 1:
        raise ValueError('trace must hold cap - 1 checks')
    for k, (d, c) in enumerate(trace):
        if converged(d, c, tau_d, tau_c):
            return k + 2
    return cap
