"""Issue #58 mathematical checks: cached-effective delta-sparse projection.

Counts violations of the stated real-arithmetic statements of
docs/phase6-recurrent-research.md section 6 on a deterministic grid of
constructed cases in exact rational arithmetic (fractions.Fraction):

* the identity W x + b - y_new = W (I - M) d under exact cache consistency;
* the residual bound ||W x + b - y_new||_2 <= ||W||_2 ||(I - M) d||_2 with
  certified rational upper bounds of ||W||_2 (spectral via exact PSD check,
  Frobenius, column triangle bound);
* the cached-effective invariant |x_i - c_i| <= theta for the threshold rule
  (missed changes are carried, not lost);
* E_r <= L_r E_(r-1) + eta_r across steps of an exact toy recurrence
  h_r = clip(W (h_(r-1) + z_r) + b), with the conservative refresh-vs-reuse
  rule (a refresh keeps L_r E_(r-1); only a dense replay resets it);
* invalidation on weight, dtype, basis, request or snapshot change.

Negative controls (deliberately wrong bounds or rules) must be violated, so
zero violations is not an insensitive checker. Negative examples show where
the statement is not claimed. The policy table counts logical work
(multiply-adds, selections, cache writes, bound evaluations, refreshes and
replays), never wall time: the #58 primary metric is measured E2E time on a
real workload and is not addressed here. Synthetic, CPU only, JSON on stdout.
"""
import json
import random
from collections import Counter
from fractions import Fraction as F

import numpy as np

from logistream.core.certified_guidance import HEURISTIC, Step, propagate, sqrt_upper
from logistream.core.sparse_delta import (
    REFRESH, REPLAY, REUSE, Context, DeltaProjection, NormBounds, fixed_mask, gram,
    is_psd, matvec, refresh_rule, sparse_update, spectral_sq_upper, sqnorm,
    threshold_mask, topk_mask)

SEED = 58
CLIP = F(2)


class Tally:
    def __init__(self):
        self.cases, self.violations, self.extra = Counter(), Counter(), Counter()
        self.controls = Counter()

    def check(self, family, ok):
        self.cases[family] += 1
        self.violations[family] += not ok

    def note(self, key, n=1):
        self.extra[key] += int(n)


def rvec(rng, n, scale=4, den=8):
    return [F(rng.randint(-scale * den, scale * den), rng.randint(1, den)) for _ in range(n)]


def rmat(rng, m, n, scale=2):
    return [rvec(rng, n, scale) for _ in range(m)]


def add(a, b):
    return [x + y for x, y in zip(a, b)]


def sub(a, b):
    return [x - y for x, y in zip(a, b)]


def affine(w, b, x):
    return add(matvec(w, x), b)


def clip(v):
    return [max(-CLIP, min(CLIP, x)) for x in v]


def rule(kind, n, rng):
    """A deterministic mask rule d -> mask, and its label."""
    if kind == 'threshold':
        theta = F(rng.randint(0, 8), 8)
        return (lambda d: threshold_mask(d, theta)), theta
    if kind == 'topk':
        k = rng.randint(0, n)
        return (lambda d: topk_mask(d, k)), k
    idx = tuple(i for i in range(n) if rng.random() < .5)
    return (lambda d: fixed_mask(n, idx)), idx


def identity_cases(t, rng):
    """One sparse update from a consistent cache; all three bound methods."""
    for trial in range(240):
        m, n = rng.randint(1, 4), rng.randint(1, 5)
        w, b = rmat(rng, m, n), rvec(rng, m)
        c = rvec(rng, n)
        y = affine(w, b, c)
        x = list(c) if trial % 12 == 0 else add(c, rvec(rng, n, 1))   # cancellation: x == c
        mask_fn, _ = rule(('threshold', 'topk', 'fixed')[trial % 3], n, rng)
        mask = mask_fn(sub(x, c))
        c_new, y_new, r, counts = sparse_update(w, c, y, x, mask)
        err = sub(affine(w, b, x), y_new)
        t.check('identity', err == matvec(w, r) and sub(x, c_new) == r)
        nb = NormBounds.of(w)
        a2 = sqnorm(err)
        t.check('residual_bound_spectral', a2 <= nb.spectral_sq * sqnorm(r))
        for method in ('frobenius', 'columns', 'best'):
            ub = nb.residual(r, method)
            t.check('residual_bound_' + method, a2 <= ub * ub)
        if x == c:
            t.check('cancellation_no_work', counts['selected'] == 0 and y_new == y and a2 == 0)
        if a2 and a2 == nb.spectral_sq * sqnorm(r):
            t.note('spectral_tight')
    # tight constructed cases: diagonal W, residual on the largest |w_ii|
    for trial in range(40):
        n = rng.randint(1, 5)
        diag = [F(rng.randint(-12, 12), rng.randint(1, 4)) for _ in range(n)]
        if all(v == 0 for v in diag):
            diag[0] = F(1)
        w = [[diag[i] if i == j else F(0) for j in range(n)] for i in range(n)]
        top = max(range(n), key=lambda i: (abs(diag[i]), -i))
        c, b = rvec(rng, n), rvec(rng, n)
        x = list(c)
        x[top] += F(rng.randint(1, 9), rng.randint(1, 9))
        _, y_new, r, _ = sparse_update(w, c, affine(w, b, c), x, fixed_mask(n, ()))
        nb = NormBounds.of(w)
        a2 = sqnorm(sub(affine(w, b, x), y_new))
        t.check('residual_bound_spectral', a2 <= nb.spectral_sq * sqnorm(r))
        t.note('spectral_tight', a2 == nb.spectral_sq * sqnorm(r))
        # wrong-direction rounding of ||W||_2^2 is violated on tight cases
        t.controls['spectral_rounded_down'] += a2 > nb.spectral_sq * (1 - F(1, 10 ** 6)) * sqnorm(r)


def all_and_no_channel_cases(t, rng):
    for _ in range(80):
        m, n = rng.randint(1, 4), rng.randint(1, 5)
        w, b, c = rmat(rng, m, n), rvec(rng, m), rvec(rng, n)
        y = affine(w, b, c)
        x = add(c, rvec(rng, n, 1))
        d = sub(x, c)
        for mask in (threshold_mask(d, 0), topk_mask(d, n), fixed_mask(n, range(n))):
            c_new, y_new, r, _ = sparse_update(w, c, y, x, mask)
            t.check('all_channel_equivalence', y_new == affine(w, b, x) and c_new == x)
        for mask in (topk_mask(d, 0), fixed_mask(n, ())):
            c_new, y_new, r, counts = sparse_update(w, c, y, x, mask)
            t.check('no_channel', c_new == c and y_new == y and r == d and counts['mac'] == 0)


def spectral_certificate_cases(t, rng):
    for trial in range(80):
        m, n = rng.randint(1, 5), rng.randint(1, 5)
        w = rmat(rng, m, n, 3)
        if trial % 10 == 0:
            w = [[F(0)] * n for _ in range(m)]
        s2, how = spectral_sq_upper(w)
        g = gram(w)
        frob = sum((sqnorm(r) for r in w), F(0))
        t.check('spectral_certificate', s2 <= frob and is_psd(
            [[(s2 if i == j else 0) - g[i][j] for j in range(len(g))] for i in range(len(g))]))
        t.note('spectral_' + how)
        sigma2 = np.linalg.norm(np.array([[float(x) for x in r] for r in w]), 2) ** 2
        t.note('spectral_slack_below_1e-6', float(s2) - sigma2 <= 1e-6 * max(1., sigma2))
    # PSD test itself on fixed matrices
    for a, want in (([[F(1), F(1)], [F(1), F(1)]], True), ([[F(1), F(2)], [F(2), F(1)]], False),
                    ([[F(0), F(1)], [F(1), F(0)]], False), ([[F(0), F(0)], [F(0), F(2)]], True),
                    ([[F(-1, 10 ** 30)]], False)):
        t.check('psd_fixed', is_psd(a) == want)


def stream_cases(t, rng):
    """Cached-effective vs last-actual delta on input streams (no recurrence)."""
    patterns = ('drift', 'alternate', 'walk', 'jumps')
    drift = {'cached_final_max': F(0), 'last_actual_final_max': F(0)}
    for trial in range(48):
        pattern = patterns[trial % 4]
        m, n = rng.randint(1, 3), rng.randint(1, 4)
        w, b = rmat(rng, m, n), rvec(rng, m)
        nb = NormBounds.of(w)
        theta = F(1, rng.randint(2, 10))
        step = [F(rng.randint(1, 4), 10) * theta for _ in range(n)]   # each below theta
        x = rvec(rng, n)
        c, y = list(x), affine(w, b, x)
        prev, ya = list(x), affine(w, b, x)                          # last-actual cache
        for s in range(30):
            if pattern == 'drift':
                x = add(x, step)
            elif pattern == 'alternate':
                x = add(x, step) if s % 2 == 0 else sub(x, step)
            elif pattern == 'walk':
                x = add(x, [v * rng.choice((-1, 1)) for v in step])
            else:
                x = add(x, step if s % 7 else rvec(rng, n, 2))
            d = sub(x, c)
            c, y, r, _ = sparse_update(w, c, y, x, threshold_mask(d, theta))
            err = sub(affine(w, b, x), y)
            t.check('stream_identity', err == matvec(w, r))
            t.check('cached_invariant', all(abs(v) <= theta for v in sub(x, c)))
            ub = nb.residual(r)
            t.check('stream_bound', sqnorm(err) <= ub * ub)
            # negative control: mask and bound on x - x_previous_actual
            dl = sub(x, prev)
            ml = threshold_mask(dl, theta)
            ya = add(ya, matvec(w, [v if keep else F(0) for v, keep in zip(dl, ml)]))
            rl = [F(0) if keep else v for v, keep in zip(dl, ml)]
            el = sub(affine(w, b, x), ya)
            ubl = nb.residual(rl)
            t.controls['last_actual_delta'] += sqnorm(el) > ubl * ubl
            prev = list(x)
        if pattern == 'drift':
            drift['cached_final_max'] = max(drift['cached_final_max'], sqnorm(err))
            drift['last_actual_final_max'] = max(drift['last_actual_final_max'], sqnorm(el))
    return {k: str(v) for k, v in drift.items()}


def scaled(rng, m, n, target):
    """Random W with certified spectral bound near target (rational scaling)."""
    w = rmat(rng, m, n)
    s2, _ = spectral_sq_upper(w)
    if s2 == 0:
        w[0][0] = F(1)
        s2 = F(1)
    f = (F(target) / F(float(s2) ** .5)).limit_denominator(1000)
    return [[f * v for v in row] for row in w]


def inputs(rng, n, steps, pattern):
    z = []
    for s in range(steps):
        if pattern == 'small':
            z.append([F(rng.randint(-2, 2), 100) for _ in range(n)])
        elif pattern == 'alternate':
            z.append([F(1, 20) * (-1) ** s for _ in range(n)])
        elif pattern == 'mixed':
            z.append(rvec(rng, n, 1) if s % 5 == 0 else [F(rng.randint(-1, 1), 50) for _ in range(n)])
        else:   # zero external input
            z.append([F(0)] * n)
    return z


def policy_rules(n):
    out = {'dense': None}
    for theta in (F(0), F(1, 50), F(1, 10), F(1, 2)):
        out[f'threshold_{theta}'] = ('cached', lambda d, th=theta: threshold_mask(d, th))
    for name, k in (('none', 0), ('one', 1), ('half', n // 2), ('all', n)):
        out[f'topk_{name}'] = ('cached', lambda d, kk=k: topk_mask(d, kk))
    for theta in (F(1, 10), F(1, 2)):
        out[f'magnitude_{theta}'] = ('magnitude', lambda v, th=theta: threshold_mask(v, th))
    return out


def trajectory(t, w, b, h0, z, tau, kind, mask_fn, row):
    """Run one policy; check E_r against the certified bound at every step."""
    n = len(h0)
    ctx = Context.make(w, b, request='traj')
    nb = NormBounds.of(w)
    lip = nb.lipschitz()
    proj = DeltaProjection()
    exact, approx = list(h0), list(h0)
    e_bound, steps_spec = F(0), []
    counts = Counter()
    naive_reset = naive_l1 = naive_no_eta = F(0)
    for r, zr in enumerate(z):
        x_exact, x_approx = add(exact, zr), add(approx, zr)
        exact = clip(affine(w, b, x_exact))
        if kind is None:
            u, _, _ = proj.project(x_approx, ctx, None, force_dense=True)
            action, e_new = refresh_rule(e_bound, lip, F(0), tau)
            counts['bound_evals'] += 1
        elif kind == 'magnitude':   # no cache: y = W (M x) + b, residual (I - M) x
            mask = mask_fn(x_approx)
            res = [F(0) if keep else v for v, keep in zip(x_approx, mask)]
            u = affine(w, b, [v if keep else F(0) for v, keep in zip(x_approx, mask)])
            counts.update(mac=len(w) * sum(mask), scanned=n, selected=sum(mask), bound_evals=1)
            action, e_new = refresh_rule(e_bound, lip, nb.residual(res), tau)
            if action != REUSE:
                u = affine(w, b, x_approx)
                counts.update(dense_refresh=1, mac=len(w) * n)
        else:
            u, eta, mode = proj.project(x_approx, ctx, mask_fn)
            action, e_new = refresh_rule(e_bound, lip, eta, tau)
            if action != REUSE and mode == 'sparse':
                u, _, _ = proj.project(x_approx, ctx, mask_fn, force_dense=True)
        if action == REPLAY:
            # dense recomputation of the whole trajectory from the exact h0
            counts.update(replay=1, mac=(r + 1) * len(w) * n)
            approx = list(exact)
            proj.invalidate()
            e_bound, steps_spec = F(0), None
            naive_reset = naive_l1 = naive_no_eta = F(0)
            continue
        approx = clip(u)
        eta_used = e_new - lip * e_bound
        if action == REFRESH:
            t.note('refresh_with_carried_error', e_bound > 0)
        e_bound = e_new
        if steps_spec is not None:
            steps_spec.append(Step(lip, (eta_used,), domain_proven=True))
        a2 = sqnorm(sub(approx, exact))
        t.check('trajectory_bound', a2 <= e_bound * e_bound)
        t.check('trajectory_within_tau', e_bound <= tau)
        if action == REFRESH:
            t.note('nonzero_error_after_refresh', a2 > 0)
        # negative controls on the same steps
        naive_reset = F(0) if action == REFRESH else lip * naive_reset + eta_used
        naive_l1 = naive_l1 + eta_used                 # Lipschitz factor ||W||_2 dropped
        naive_no_eta = lip * naive_no_eta              # projection residual dropped
        t.controls['refresh_resets_trajectory_error'] += a2 > naive_reset ** 2
        t.controls['omit_lipschitz_of_W'] += a2 > naive_l1 ** 2
        t.controls['omit_projection_residual'] += a2 > naive_no_eta ** 2
    if steps_spec:
        status, bounds = propagate(0, steps_spec)
        t.check('propagate_consistency', status == 'CERTIFIED' and bounds[-1] == e_bound)
    counts.update(proj.counts)
    counts['steps'] += len(z)
    row.update(counts)


def trajectory_cases(t, rng):
    tau = F(1, 10)
    rows = {}
    for trial in range(36):
        n = rng.randint(2, 4)
        contractive = trial % 2 == 0
        w = scaled(rng, n, n, F(3, 5) if contractive else F(3, 2))
        b = rvec(rng, n, 1)
        if NormBounds.of(w).lipschitz() > 1:
            t.note('noncontractive_trajectories')
        h0 = [max(-CLIP, min(CLIP, v)) for v in rvec(rng, n, 1)]
        z = inputs(rng, n, 10, ('small', 'alternate', 'mixed', 'zero')[trial % 4])
        for name, spec in policy_rules(n).items():
            kind, fn = (None, None) if spec is None else spec
            row = rows.setdefault(name, Counter())
            trajectory(t, w, b, h0, z, tau, kind, fn, row)
    return {k: dict(sorted(v.items())) for k, v in rows.items()}


def invalidation_cases(t, rng):
    for trial in range(30):
        n = rng.randint(1, 4)
        w, b = rmat(rng, n, n), rvec(rng, n)
        base = Context.make(w, b, dtype='rational', basis='I', request=1, snapshot=1)
        w2 = [list(r) for r in w]
        w2[rng.randrange(n)][rng.randrange(n)] += F(1, 3)
        changes = {
            'weights': Context.make(w2, b, dtype='rational', basis='I', request=1, snapshot=1),
            'dtype': Context.make(w, b, dtype='float32', basis='I', request=1, snapshot=1),
            'basis': Context.make(w, b, dtype='rational', basis='R', request=1, snapshot=1),
            'request': Context.make(w, b, dtype='rational', basis='I', request=2, snapshot=1),
            'snapshot': Context.make(w, b, dtype='rational', basis='I', request=1, snapshot=2),
        }
        x0 = rvec(rng, n)
        x1 = add(x0, rvec(rng, n, 1))
        for name, ctx in changes.items():
            proj = DeltaProjection()
            proj.project(x0, base, lambda d: topk_mask(d, 0))
            y, eta, mode = proj.project(x1, ctx, lambda d: topk_mask(d, 0))
            t.check('invalidation', mode == 'dense' and eta == 0 and proj.counts['invalidations'] == 1
                    and y == affine(ctx.weights, ctx.bias, x1))
        # negative control: keep the stale cache after a weight change
        y0 = affine(w, b, x0)
        _, y_new, r, _ = sparse_update(w2, x0, y0, x1, topk_mask(sub(x1, x0), n))
        ub = NormBounds.of(w2).residual(r)   # r = 0: the stale bound claims exactness
        t.controls['stale_cache_after_weight_change'] += sqnorm(sub(affine(w2, b, x1), y_new)) > ub * ub


def mask_rule_cases(t):
    t.check('mask_rule', topk_mask([F(1), F(-2), F(2), F(0)], 1) == (False, True, False, False))
    t.check('mask_rule', topk_mask([F(1), F(1), F(1)], 2) == (True, True, False))
    t.check('mask_rule', threshold_mask([F(1, 2), F(-1, 2), F(3, 4)], F(1, 2)) == (False, False, True))
    t.check('mask_rule', threshold_mask([F(0), F(1, 10 ** 30)], 0) == (False, True))
    t.check('mask_rule', fixed_mask(3, (2, 0)) == (True, False, True))


def rejection_cases(t):
    w = [[F(1), F(2)], [F(3), F(4)]]
    bad_calls = [
        lambda: sparse_update(w, [0, 0], [0, 0], [float('nan'), 0], (True, True)),
        lambda: sparse_update(w, [0, 0], [0, 0], [float('inf'), 0], (True, True)),
        lambda: sparse_update(w, [0, 0], [0, 0], [True, 0], (True, True)),
        lambda: sparse_update(w, [0, 0], [0, 0], [0, 0], (True,)),
        lambda: sparse_update(w, [0, 0], [0, 0], [0, 0], (1, 0)),
        lambda: sparse_update(w, [0, 0], [0], [0, 0], (True, True)),
        lambda: sparse_update([[1, 2], [3]], [0, 0], [0, 0], [0, 0], (True, True)),
        lambda: sparse_update([], [0], [0], [0], (True,)),
        lambda: topk_mask([1, 2], 3),
        lambda: topk_mask([1, 2], True),
        lambda: threshold_mask([1, 2], -1),
        lambda: threshold_mask({1, 2}, 0),
        lambda: fixed_mask(2, (2,)),
        lambda: refresh_rule(0, 1, 0, -1),
        lambda: refresh_rule(float('nan'), 1, 0, 1),
        lambda: Context.make(w, [0]),
        lambda: DeltaProjection().project([0, 0], 'ctx', None),
        lambda: DeltaProjection(method='spectral_guess'),
        lambda: NormBounds.of(w).residual([1, 2, 3]),
        lambda: is_psd([[F(1), F(2)], [F(3), F(1)]]),
    ]
    for fn in bad_calls:
        try:
            fn()
            ok = False
        except ValueError:
            ok = True
        t.check('rejects_invalid_input', ok)


def negative_examples():
    out = {}
    # 1. Nonlinear layer: caching the upstream input of y = W relu(x) and
    # applying W to the upstream delta. Full mask, so the stated residual is 0.
    w, b = [[F(1), F(-1)]], [F(0)]
    relu = lambda v: [max(F(0), a) for a in v]
    c, x = [F(1), F(-1)], [F(-1), F(2)]
    y = affine(w, b, relu(c))
    _, y_new, r, _ = sparse_update(w, c, y, x, (True, True))
    actual = sqnorm(sub(affine(w, b, relu(x)), y_new))
    bound = NormBounds.of(w).residual(r)
    out['nonlinear_upstream_delta'] = {'status': HEURISTIC, 'bound': str(bound),
                                       'actual_sq': str(actual), 'exceeds': actual > bound ** 2}
    # 2. float64 incremental updates: cache drift e_cache is not covered by the
    # exact-arithmetic bound (0 with all channels selected). NUMERICAL.
    rng = np.random.default_rng(SEED)
    n = 8
    wf, bf = rng.standard_normal((n, n)), rng.standard_normal(n)
    xf = rng.standard_normal(n)
    cf, yf = xf.copy(), wf @ xf + bf
    for _ in range(500):
        xf = xf + rng.standard_normal(n) * 1e-3
        yf = yf + wf @ (xf - cf)
        cf = xf.copy()
    wq = [[F(float(v)) for v in row] for row in wf]
    exact = add(matvec(wq, [F(float(v)) for v in cf]), [F(float(v)) for v in bf])
    drift = sqnorm(sub([F(float(v)) for v in yf], exact))
    out['float64_cache_drift'] = {'status': HEURISTIC, 'label': 'NUMERICAL', 'real_bound': '0',
                                  'drift_l2_upper_le_1e-9': sqrt_upper(drift, 20) <= F(1, 10 ** 9),
                                  'exceeds': drift > 0}
    # 3. Noncontractive recurrence: the certified bound grows like L^r even with
    # tiny residuals, so a fixed budget forces replays (not a violation).
    status, b3 = propagate(0, [Step(F(3, 2), (F(1, 1000),), True)] * 20)
    out['noncontractive_growth'] = {'status': status, 'bound_after_20': str(b3[-1]),
                                    'exceeds': b3[-1] > F(1, 10)}
    return out


def run(seed=SEED):
    rng = random.Random(seed)
    t = Tally()
    identity_cases(t, rng)
    all_and_no_channel_cases(t, rng)
    spectral_certificate_cases(t, rng)
    drift = stream_cases(t, rng)
    policy = trajectory_cases(t, rng)
    invalidation_cases(t, rng)
    mask_rule_cases(t)
    rejection_cases(t)
    total = sum(t.violations.values())
    return {
        'issue': 58,
        'arithmetic': ('fractions.Fraction (exact rational); NumPy only proposes spectral-norm '
                       'candidates (accepted after an exact PSD check) and runs the float64 '
                       'drift negative example'),
        'seed': seed,
        'cases': dict(sorted(t.cases.items())),
        'violations': dict(sorted(t.violations.items())),
        'total_cases': sum(t.cases.values()),
        'total_violations': total,
        'statement_status': 'NO_VIOLATION' if total == 0 else 'VIOLATED',
        'diagnostics': dict(sorted(t.extra.items())),
        'drift_stream_final_error_sq': drift,
        'negative_controls_violated': dict(sorted(t.controls.items())),
        'negative_examples': negative_examples(),
        'policy_counts': policy,
        'scope': ('real-arithmetic statements on exactly represented inputs; logical work counts, '
                  'not wall time; the #58 primary metric (E2E p50 wall-time ratio on a measured '
                  'workload) is not evaluated; float execution needs a separate e_cache bound'),
    }


if __name__ == '__main__':
    print(json.dumps(run(), indent=2, sort_keys=True))
