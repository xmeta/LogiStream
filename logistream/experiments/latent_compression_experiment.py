"""Issue #60 mathematical checks: conditional low-rank compression of retained states.

Checks docs/phase6-recurrent-research.md section 8 and the #60 row of
section 9 on a deterministic grid:

* EXACT (integer / fractions.Fraction): the storage condition
  d + d k + R k < R d  <=>  k < d (R-1)/(R+d), the R = 2 consequence (only
  k = 0 saves), the primary bytes ratio and the admission decision; the
  decomposition h = mu + U c + e, e orthogonal to U and the Pythagoras
  identity on exactly orthonormal rational (Cayley) bases; full rank,
  rank 0, in-span and identical states; the #59 contrast bound and argmax
  agreement when the contrast reads compressed states.
* NUMERICAL (NumPy SVD, explicit tolerance, not certified): orthonormality of
  a fitted basis, Eckart-Young residual, causal prefix fitting, changing
  subspace and outliers. The a-posteriori error of the stored float values is
  computed exactly.

Negative controls (wrong bounds) must be violated; negative examples show
where compression must be rejected. No learning, no trained reconstruction,
no performance claim. No workload needing R > 2 retained states has been
demonstrated in this repository (the section 9 Stage E precondition), so the
#60 issue status is not evaluated; the decision grid is hypothetical. Synthetic, CPU only, JSON on stdout.
"""
import json
import random
from collections import Counter
from fractions import Fraction as F

import numpy as np

from logistream.core.certified_guidance import certified_argmax, contrast, head_logit_bound
from logistream.core.latent_compression import (
    PRIMARY_RATIO, bytes_ratio, cayley_basis, contrast_state_bound, decide, encode, fit_basis,
    is_orthonormal, max_rank, mean, residual_sq, saves, savings_threshold, storage_scalars,
    stored_bytes, stored_error_sq)

SEED = 60
WS = [F(0), F(1, 3), F(1), F(7, 2), F(-1, 2)]
NUM_TOL = 1e-9


class Tally:
    def __init__(self):
        self.cases, self.violations, self.extra, self.controls = Counter(), Counter(), Counter(), Counter()

    def check(self, family, ok):
        self.cases[family] += 1
        self.violations[family] += not ok

    def note(self, key, n=1):
        self.extra[key] += int(n)


def rvec(rng, n, scale=4, den=8):
    return [F(rng.randint(-scale * den, scale * den), rng.randint(1, den)) for _ in range(n)]


def sq(v):
    return sum((x * x for x in v), F(0))


def skew(rng, d):
    s = [[F(0)] * d for _ in range(d)]
    for i in range(d):
        for j in range(i + 1, d):
            s[i][j] = F(rng.randint(-5, 5), rng.randint(1, 4))
            s[j][i] = -s[i][j]
    return s


def round6(x):
    """Six significant digits: NUMERICAL values depend on the LAPACK build."""
    return float(f'{float(x):.6g}')


def storage_cases(t):
    ds = list(range(1, 33)) + [64, 128, 256]
    Rs = list(range(1, 33)) + [64]
    for d in ds:
        for R in Rs:
            thr = savings_threshold(d, R)
            ks = [k for k in range(d + 1) if saves(d, R, k)]
            t.check('savings_condition', all(saves(d, R, k) == (k < thr) for k in range(d + 1)))
            if R == 2:
                t.check('R2_only_rank_zero', ks == [0] and thr < 1)
            if R == 1:
                t.check('R1_never_saves', ks == [])
            t.check('full_rank_no_savings', not saves(d, R, d))
            for e, meta, sb in ((0, 0, 8), (2 if R >= 2 else 0, 64, 8), (0, 16, 4)):
                for k in range(d + 1):
                    lhs = 5 * ((d + d * k + R * k + e * d) * sb + meta)
                    t.check('bytes_ratio', (bytes_ratio(d, R, k, e, meta, sb) < PRIMARY_RATIO) == (lhs < 4 * R * d * sb))
                best = max_rank(d, R, e, meta, sb)
                t.check('max_rank', best is None or all(
                    (bytes_ratio(d, R, k, e, meta, sb) < PRIMARY_RATIO) == (k <= best) for k in range(d + 1)))
    s = storage_scalars(8, 4, 2, shared_basis=True)
    t.check('shared_basis_split', s['lowrank'] == s['codes'] == 8 and s['basis'] == 24)
    table = {}
    for d in (64, 128, 256):
        for R in (2, 4, 8, 16, 32):
            table[f'd{d}_R{R}'] = {
                'savings_threshold': str(savings_threshold(d, R)),
                'max_k_ratio_lt_0.80': max_rank(d, R),
                'max_k_ratio_lt_0.80_with_2_endpoints_64B_meta': max_rank(d, R, 2, 64),
                'endpoint_only_bytes_ratio': str(F(2 * d, R * d)),
            }
    return table


def exact_cases(t, rng):
    argmax_diag = Counter()
    for trial in range(200):
        d = rng.randint(1, 5)
        k = (0, d)[trial % 2] if trial % 5 == 0 else rng.randint(0, d)
        R = rng.randint(1, 6)
        cols = cayley_basis(skew(rng, d), d)
        t.check('cayley_orthonormal', is_orthonormal(cols))
        u = cols[:k]
        kind = trial % 4
        if kind == 0:     # generic states
            h = [rvec(rng, d) for _ in range(R)]
        elif kind == 1:   # states in mu + span(U): lossless at rank k
            base = rvec(rng, d)
            h = []
            for _ in range(R):
                a = rvec(rng, k) if k else []
                x = list(base)
                for ai, col in zip(a, u):
                    x = [p + ai * q for p, q in zip(x, col)]
                h.append(x)
        elif kind == 2:   # identical states
            x = rvec(rng, d)
            h = [list(x) for _ in range(R)]
        else:             # one outlier
            h = [rvec(rng, d, 1) for _ in range(R)]
            h[rng.randrange(R)] = [v * 50 for v in rvec(rng, d)]
        mu = mean(h)
        if kind == 1:
            mu = list(base)
        codes, res = encode(h, mu, u)
        for x, c, e in zip(h, codes, res):
            rec = list(mu)
            for ci, col in zip(c, u):
                rec = [p + ci * q for p, q in zip(rec, col)]
            t.check('decomposition_identity', [a + b for a, b in zip(rec, e)] == x)
            t.check('residual_orthogonal', all(sum(a * b for a, b in zip(e, col)) == 0 for col in u))
            t.check('pythagoras', sq([a - b for a, b in zip(x, mu)]) == sq(c) + residual_sq(e))
            if k == d:
                t.check('full_rank_lossless', residual_sq(e) == 0)
            if k == 0:
                t.check('rank_zero_residual', e == [a - b for a, b in zip(x, mu)])
            if kind in (1, 2):
                t.check('in_span_lossless', residual_sq(e) == 0)
            # negative control: a non-orthonormal basis (2U) breaks Pythagoras
            if k:
                c2, e2 = encode([x], mu, [[2 * v for v in col] for col in u])
                t.controls['pythagoras_nonorthonormal_basis'] += (
                    sq([a - b for a, b in zip(x, mu)]) != sq(c2[0]) + residual_sq(e2[0]))
        if R < 2:
            continue
        # contrast of two retained states read back from the compressed history
        ir, ij = R - 1, 0
        rec = [[a - b for a, b in zip(x, e)] for x, e in zip(h, res)]   # mu + U c
        er2, ej2 = residual_sq(res[ir]), residual_sq(res[ij])
        for w in WS:
            exact = contrast(h[ir], h[ij], w)
            approx = contrast(rec[ir], rec[ij], w)
            err2 = sq([a - b for a, b in zip(approx, exact)])
            bound = contrast_state_bound(er2, ej2, w)
            t.check('contrast_from_compression', err2 <= bound * bound)
            if w >= 0:   # dropping the w E_j term is wrong when e_j matters
                lone = contrast_state_bound(er2, 0, w)
                t.controls['contrast_drop_ej'] += err2 > lone * lone
            # candidate head: certified argmax from compressed states
            n = rng.randint(1, 4)
            head = [rvec(rng, d, 1) for _ in range(n)]
            le = [sum(p * q for p, q in zip(row, exact)) for row in head]
            la = [sum(p * q for p, q in zip(row, approx)) for row in head]
            eps = head_logit_bound(head, bound)
            pick = certified_argmax(la, eps)
            top = max(range(n), key=lambda i: le[i])
            argmax_diag['actual_agree'] += le[max(range(n), key=lambda i: la[i])] == le[top]
            argmax_diag['requests'] += 1
            if pick is None:
                argmax_diag['abstained'] += 1
            else:
                argmax_diag['certified'] += 1
                t.check('argmax_from_compression', all(le[pick] > le[i] for i in range(n) if i != pick))
    return dict(argmax_diag)


def numerical_cases(t, rng):
    """NUMERICAL checks with tolerance NUM_TOL; never counted as certified."""
    nrng = np.random.default_rng(SEED)
    out = {'fits': 0, 'stored_vs_float_residual_max_gap_le_1e-12': 0}
    for trial in range(40):
        d, R = int(nrng.integers(2, 9)), int(nrng.integers(3, 13))
        k = int(nrng.integers(0, d + 1))
        true_rank = int(nrng.integers(0, d + 1))
        x = nrng.standard_normal((R, true_rank)) @ nrng.standard_normal((true_rank, d)) \
            + 1e-3 * nrng.standard_normal((R, d)) + nrng.standard_normal(d)
        h = [[F(float(v)) for v in row] for row in x]
        mu, u, check = fit_basis(h, k)
        t.check('numerical_orthonormal', check['orthonormality_defect'] <= NUM_TOL)
        centered = x - mu
        resid = centered - centered @ u @ u.T
        sv = np.linalg.svd(centered, compute_uv=False)
        trailing = float(np.sum(sv[k:] ** 2))
        total = float(np.sum(resid ** 2))
        t.check('numerical_eckart_young', abs(total - trailing) <= NUM_TOL * max(1., float(np.sum(sv ** 2))))
        q, _ = np.linalg.qr(nrng.standard_normal((d, d)))
        rnd = centered - centered @ q[:, :k] @ q[:, :k].T
        t.check('numerical_svd_not_worse_than_random', total <= float(np.sum(rnd ** 2)) + NUM_TOL)
        exact = stored_error_sq(h, mu, u)
        gap = max(abs(float(e) - float(np.sum(r ** 2))) for e, r in zip(exact, resid))
        out['stored_vs_float_residual_max_gap_le_1e-12'] += gap <= 1e-12
        out['fits'] += 1
        # causal prefix: altering states after the prefix leaves the fit unchanged
        p = int(nrng.integers(1, R))
        h2 = [list(r) for r in h]
        for r in range(p, R):
            h2[r] = [v + 7 for v in h2[r]]
        mu_a, u_a, _ = fit_basis(h, min(k, d), prefix=p)
        mu_b, u_b, _ = fit_basis(h2, min(k, d), prefix=p)
        t.check('numerical_causal_prefix_fit', np.array_equal(mu_a, mu_b) and np.array_equal(u_a, u_b))
    # changing subspace: a basis fitted on a prefix misses a new direction
    base = nrng.standard_normal((6, 1)) @ np.array([[1., 0., 0., 0.]])
    later = nrng.standard_normal((6, 1)) @ np.array([[0., 0., 1., 0.]])
    h = [[F(float(v)) for v in row] for row in np.vstack([base, later])]
    mu, u, _ = fit_basis(h, 1, prefix=6)
    errs = stored_error_sq(h, mu, u)
    out['changing_subspace_prefix_error_le_1e-20'] = max(errs[:6]) <= F(1, 10 ** 20)
    out['changing_subspace_later_error_max'] = round6(max(errs[6:]))
    t.check('numerical_changing_subspace_detected', max(errs[6:]) > 100 * max(max(errs[:6]), F(1, 10 ** 20)))
    # outlier: one large state takes the rank-1 direction away from the inliers
    inl = nrng.standard_normal((10, 1)) @ np.array([[1., 1., 0.]]) / np.sqrt(2)
    out_row = np.array([[0., 0., 40.]])
    hi = [[F(float(v)) for v in row] for row in np.vstack([inl, out_row])]
    mu_o, u_o, _ = fit_basis(hi, 1)
    e_in = sum(stored_error_sq(hi[:10], *fit_basis(hi[:10], 1)[:2]))
    e_out = sum(stored_error_sq(hi[:10], mu_o, u_o))
    out['outlier_inlier_error_without_le_1e-20'] = e_in <= F(1, 10 ** 20)
    out['outlier_inlier_error_with'] = round6(e_out)
    t.check('numerical_outlier_degrades_inliers', e_out > e_in)
    return {k: (v if isinstance(v, (float, bool)) else int(v)) for k, v in sorted(out.items())}


def decision_cases(t):
    allowed = Counter()
    tau = F(1, 10)
    for workload in (False, True):
        for R in (2, 3, 4, 8, 16):
            for d in (8, 16, 64):
                for k in sorted({0, 1, 2, 4, 8, d // 2, d}):
                    for e in (0, 2):
                        for meta in (0, 64):
                            for res in ((F(0), F(0)), (F(1, 10 ** 4), F(1, 4 * 10 ** 4)), (F(1), F(0))):
                                for w in (F(0), F(1), F(3)):
                                    dec = decide(d, R, k, multiple_history_workload=workload,
                                                 contrast_residual_sq=res, w=w, tau=tau,
                                                 endpoints=e, metadata_bytes=meta)
                                    raw = R * d * 8
                                    low = (d + d * k + R * k + e * d) * 8 + meta
                                    er, ej = {F(0): F(0), F(1, 10 ** 4): F(1, 100),
                                              F(1, 4 * 10 ** 4): F(1, 200), F(1): F(1)}[res[0]], \
                                        {F(0): F(0), F(1, 4 * 10 ** 4): F(1, 200)}[res[1]]   # exact roots
                                    want = (workload and R > 2 and d + d * k + R * k + e * d < R * d
                                            and 5 * low < 4 * raw)
                                    t.check('decision_state_bound_exact', dec.state_bound == (1 + w) * er + w * ej)
                                    ok = dec.allowed == (want and (1 + w) * er + w * ej <= tau)
                                    t.check('decision_consistency', ok)
                                    if want and not (dec.state_bound <= tau):
                                        t.note('rejected_only_by_tau')
                                    if (1 + w) * er + w * ej > tau:
                                        t.check('decision_rejects_large_error', not dec.allowed)
                                    if R == 2 or not workload:
                                        t.check('decision_rejects_without_R_gt_2_workload', not dec.allowed)
                                    allowed['allowed' if dec.allowed else 'rejected'] += 1
    return dict(allowed)


def rejection_cases(t):
    bad = [
        lambda: storage_scalars(0, 2, 0), lambda: storage_scalars(4, 0, 0),
        lambda: storage_scalars(4, 2, 5), lambda: storage_scalars(4, 2, -1),
        lambda: storage_scalars(4, 2, True), lambda: storage_scalars(4.0, 2, 1),
        lambda: storage_scalars(4, 2, 1, endpoints=3),
        lambda: stored_bytes(4, 2, 1, scalar_bytes=0), lambda: stored_bytes(4, 2, 1, metadata_bytes=-1),
        lambda: encode([[1, 2], [3]], [0, 0], []), lambda: encode([], [0], []),
        lambda: encode([[float('nan'), 1]], [0, 0], []), lambda: encode([[1, 2]], [0], []),
        lambda: encode([[1, 2]], [0, 0], [[1, 0, 0]]), lambda: encode({(1, 2)}, [0, 0], []),
        lambda: cayley_basis([[0, 1], [1, 0]], 1), lambda: cayley_basis([[0, 1], [-1, 0]], 3),
        lambda: fit_basis([[1, 2], [3, 4]], 3), lambda: fit_basis([[1, 2], [3, 4]], 1, prefix=0),
        lambda: fit_basis([[1, 2], [3, 4]], 1, prefix=3),
        lambda: decide(4, 3, 1, multiple_history_workload=True, contrast_residual_sq=(0, 0), w=1, tau=-1),
        lambda: decide(4, 3, 1, multiple_history_workload=True, contrast_residual_sq=(-1, 0), w=1, tau=1),
    ]
    for fn in bad:
        try:
            fn()
            ok = False
        except ValueError:
            ok = True
        t.check('rejects_invalid_input', ok)


def negative_examples():
    out = {}
    # 1. Plain LoopCD, R = 2: only k = 0 saves; the two states then
    # reconstruct to their mean, so both endpoints carry error ||h1-h2||/2.
    h = [[F(1), F(0), F(2)], [F(-1), F(4), F(0)]]
    _, res = encode(h, mean(h), [])
    out['loopcd_R2_rank0'] = {'saves': saves(3, 2, 0), 'saves_k1': saves(3, 2, 1),
                              'endpoint_error_sq': [str(residual_sq(e)) for e in res],
                              'ratio_with_exact_endpoints': str(bytes_ratio(3, 2, 0, endpoints=2)),
                              'exceeds': residual_sq(res[0]) > 0}
    # 2. Full rank is lossless but never saves storage (counterexample to
    # "compression without loss").
    out['full_rank_counterexample'] = {'d': 16, 'R': 8, 'ratio': str(bytes_ratio(16, 8, 16)),
                                       'exceeds': bytes_ratio(16, 8, 16) >= 1}
    # 3. Near tie: compressed endpoints flip the exact argmax; the certified
    # rule abstains instead of agreeing.
    hr, hj = [F(1), F(0)], [F(0), F(0)]
    rec_r = [F(0), F(0)]                       # rank 0 about mu = 0: e_R = hr
    head = [[F(1), F(0)], [F(0), F(0)]]        # candidate 0 wins by 1 exactly
    lie = [sum(a * b for a, b in zip(row, contrast(hr, hj, 1))) for row in head]
    lia = [sum(a * b for a, b in zip(row, contrast(rec_r, hj, 1))) for row in head]
    bound = contrast_state_bound(residual_sq(hr), 0, 1)
    pick = certified_argmax(lia, head_logit_bound(head, bound))
    out['near_tie_flip'] = {'certified': pick, 'exact_top': max(range(2), key=lambda i: lie[i]),
                            'approx_top_tied': lia[0] == lia[1], 'exceeds': pick is None and lie[0] != lie[1]}
    # 4. The "full mean" of all R retained states is not causal: changing the
    # last state changes the codes of every earlier state.
    u = [[F(1), F(0)]]
    a = [[F(1), F(2)], [F(3), F(0)], [F(5), F(1)]]
    b = [list(r) for r in a]
    b[-1] = [F(50), F(1)]
    ca, _ = encode(a, mean(a), u)
    cb, _ = encode(b, mean(b), u)
    out['full_mean_not_causal'] = {'first_code_before': str(ca[0][0]), 'first_code_after': str(cb[0][0]),
                                   'exceeds': ca[0] != cb[0]}
    return out


def run(seed=SEED):
    rng = random.Random(seed)
    t = Tally()
    table = storage_cases(t)
    argmax = exact_cases(t, rng)
    numerical = numerical_cases(t, rng)
    decisions = decision_cases(t)
    rejection_cases(t)
    exact_fam = {k: v for k, v in t.cases.items() if not k.startswith('numerical_')}
    exact_viol = sum(v for k, v in t.violations.items() if not k.startswith('numerical_'))
    num_viol = sum(v for k, v in t.violations.items() if k.startswith('numerical_'))
    return {
        'issue': 60,
        'arithmetic': ('exact integer / fractions.Fraction for storage, decisions and identities on '
                       'Cayley bases; NUMERICAL families (prefix numerical_) use a NumPy SVD with '
                       f'tolerance {NUM_TOL} and are not certified'),
        'seed': seed,
        'cases': dict(sorted(t.cases.items())),
        'violations': dict(sorted(t.violations.items())),
        'total_exact_cases': sum(exact_fam.values()),
        'total_exact_violations': exact_viol,
        'total_numerical_cases': sum(t.cases.values()) - sum(exact_fam.values()),
        'total_numerical_failures': num_viol,
        'statement_status': 'NO_VIOLATION' if exact_viol == 0 else 'VIOLATED',
        'issue_status': ('NOT_EVALUATED (no R > 2 retained-state workload demonstrated; section 8 '
                         'says reject before implementation; decision_grid is hypothetical)'),
        'diagnostics': dict(sorted(t.extra.items())),
        'argmax_from_compression': argmax,
        'numerical_diagnostics': numerical,
        'decision_grid': decisions,
        'byte_table': table,
        'negative_controls_violated': dict(sorted(t.controls.items())),
        'negative_examples': negative_examples(),
        'scope': ('storage counts and real-arithmetic identities on exactly represented inputs; '
                  'SVD fitting is numerical; no workload, learning or wall-time claim'),
    }


if __name__ == '__main__':
    print(json.dumps(run(), indent=2, sort_keys=True))
