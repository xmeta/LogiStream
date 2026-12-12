"""Issue #59: count violations of the stated guidance bounds in exact rational arithmetic.

Primary metric (docs/phase6-recurrent-research.md section 9): the number of
constructed cases on which a stated real-arithmetic bound is violated;
SUPPORTED iff 0. Negative controls (deliberately wrong bounds) must be
violated, so a zero count is not an insensitive checker: the bound, cap,
propagation and head controls are evaluated on the same random cases; the two
argmax margin controls are one hand-constructed case each.
Negative examples show where the stated assumptions are required; they are
reported separately and are not violations of the stated bound, because the
bound is not claimed there (the step is labelled HEURISTIC/UNCERTIFIED).

Everything is synthetic and CPU only. Output: JSON on stdout.
"""
import json
import random
from fractions import Fraction as F

import numpy as np

from logistream.core.certified_guidance import (
    CERTIFIED, HEURISTIC, Step, certified_argmax, contrast, contrast_bound,
    head_logit_bound, l1, linf, propagate, same_candidates, sqrt_upper, w_cap)

SEED = 59
WS = [F(0), F(1, 3), F(1), F(7, 2), F(10) ** 6, F(-1, 2), F(-3)]
NORMS = {'linf': linf, 'l1': l1}


class Tally:
    def __init__(self):
        self.cases = {}
        self.violations = {}
        self.extra = {}

    def check(self, family, ok):
        self.cases[family] = self.cases.get(family, 0) + 1
        self.violations[family] = self.violations.get(family, 0) + (not ok)

    def note(self, key, n=1):
        self.extra[key] = self.extra.get(key, 0) + n


def rvec(rng, d, scale=10):
    return [F(rng.randint(-scale * 8, scale * 8), rng.randint(1, 8)) for _ in range(d)]


def mat_inf(a):
    """Induced l_inf norm (max absolute row sum), exact."""
    return max(sum(abs(x) for x in row) for row in a)


def mat_l1(a):
    return max(sum(abs(row[c]) for row in a) for c in range(len(a[0])))


def matvec(a, v):
    return [sum(x * y for x, y in zip(row, v)) for row in a]


def add(a, b):
    return [x + y for x, y in zip(a, b)]


def scale_to(rng, d, size, norm):
    """Random rational vector with exactly the given l_inf or l1 norm."""
    v = rvec(rng, d)
    if all(x == 0 for x in v):
        v[0] = F(1)
    n = linf(v, [0] * d) if norm == 'linf' else l1(v, [0] * d)
    return [x * size / n for x in v]


def contrast_cases(t, rng):
    """E_CD <= |1+w| E_R + |w| E_j, including tight and cancelling errors."""
    controls = {'drop_w_er': 0, 'drop_w_ej': 0}
    for norm, dist in NORMS.items():
        for trial in range(60):
            d = rng.randint(1, 6)
            hr, hj = rvec(rng, d), rvec(rng, d)
            kind = trial % 4
            if kind == 0:   # independent errors
                dr, dj = rvec(rng, d, 1), rvec(rng, d, 1)
            elif kind == 1:  # aligned worst case: d_j = -d_r (tight for w >= 0)
                dr = scale_to(rng, d, F(1, rng.randint(1, 9)), norm); dj = [-x for x in dr]
            elif kind == 2:  # cancellation: identical errors cancel the w terms
                dr = rvec(rng, d, 1); dj = list(dr)
            else:            # zero errors
                dr = dj = [F(0)] * d
            er, ej = dist(add(hr, dr), hr), dist(add(hj, dj), hj)
            for w in WS:
                actual = dist(contrast(add(hr, dr), add(hj, dj), w), contrast(hr, hj, w))
                bound = contrast_bound(er, ej, w)
                t.check('contrast_bound', actual <= bound)
                if actual == bound and er + ej > 0:
                    t.note('contrast_tight')
                if kind == 2 and actual < bound:
                    t.note('contrast_cancellation_slack')
                if w >= 0:
                    controls['drop_w_er'] += actual > er + w * ej       # (1+w) -> 1
                    controls['drop_w_ej'] += actual > (1 + w) * er      # w E_j omitted
    return controls


def cap_cases(t, rng):
    """Boundary cases of the admissible upper limit of w."""
    controls = {'cap_without_er_in_denominator': 0}
    fixed = [  # (E_R, E_j, tau, w_max, expected)
        (F(1), F(2), F(1), F(5), F(0)),           # E_R = tau -> only w = 0
        (F(3, 2), F(1), F(1), F(5), None),        # E_R > tau -> no nonnegative w
        (F(0), F(0), F(1), F(5), F(5)),           # both zero -> policy cap only
        (F(0), F(0), F(0), F(5), F(5)),           # zero bounds, tau = 0
        (F(0), F(1), F(0), F(5), F(0)),           # tau = 0 with E_j > 0
        (F(1, 10 ** 30), F(0), F(1), F(10) ** 9, F(10) ** 9),  # near-zero denominator
        (F(1, 2), F(1, 2), F(1), F(10) ** 9, F(1, 2)),
    ]
    for er, ej, tau, wmax, want in fixed:
        got = w_cap(er, ej, tau, wmax)
        t.check('w_cap_boundary', got == want)
    for _ in range(300):
        er = F(rng.randint(0, 40), rng.randint(1, 20))
        ej = F(rng.randint(0, 40), rng.randint(1, 20))
        tau = F(rng.randint(0, 40), rng.randint(1, 10))
        wmax = F(rng.randint(0, 10 ** 6), rng.randint(1, 7))
        w = w_cap(er, ej, tau, wmax)
        if w is None:
            # consistency only (restates the E_R > tau rule), not counted as a case
            assert er > tau and contrast_bound(er, ej, 0) > tau
            t.note('w_cap_none')
            continue
        t.check('w_cap', 0 <= w <= wmax and contrast_bound(er, ej, w) <= tau)
        if w < wmax:  # maximal: any larger w leaves tau
            t.check('w_cap', contrast_bound(er, ej, w + F(1, 10 ** 12)) > tau)
        if ej > 0 and tau >= er:
            wrong = min(wmax, (tau - er) / ej)
            controls['cap_without_er_in_denominator'] += contrast_bound(er, ej, wrong) > tau
    return controls


def propagate_cases(t, rng):
    """E_r <= L_r E_(r-1) + eta_r on exact affine recurrences with memory reads."""
    controls = {'omit_memory_read': 0}
    for norm, mnorm in (('linf', mat_inf), ('l1', mat_l1)):
        dist = NORMS[norm]
        for trial in range(40):
            d, m, steps = rng.randint(1, 4), rng.randint(1, 3), rng.randint(1, 8)
            h = rvec(rng, d); ht = add(h, rvec(rng, d, 1))
            e0 = dist(ht, h)
            spec, actual = [], []
            grow = trial % 2 == 1  # alternate contractive and noncontractive maps
            for r in range(steps):
                a = [[F(rng.randint(-6, 6), 4 if grow else 12) for _ in range(d)] for _ in range(d)]
                b = [[F(rng.randint(-4, 4), 5) for _ in range(m)] for _ in range(d)]
                c = rvec(rng, d)
                u = rvec(rng, m)                      # exact memory read / feedback
                eu = F(rng.randint(0, 3), 10)
                ut = add(u, scale_to(rng, m, eu, norm) if eu else [F(0)] * m)
                local = F(rng.randint(0, 3), 20)
                delta = scale_to(rng, d, local, norm) if local else [F(0)] * d
                h = add(add(matvec(a, h), matvec(b, u)), c)
                ht = add(add(add(matvec(a, ht), matvec(b, ut)), c), delta)
                spec.append(Step(mnorm(a), (local, mnorm(b) * eu), True))
                actual.append(dist(ht, h))
                if mnorm(a) > 1:
                    t.note('noncontractive_steps')
            status, bounds = propagate(e0, spec)
            t.check('propagate', status == CERTIFIED and all(x <= y for x, y in zip(actual, bounds)))
            _, no_mem = propagate(e0, [Step(s.lipschitz, s.eta[:1], True) for s in spec])
            controls['omit_memory_read'] += any(x > y for x, y in zip(actual, no_mem))
    return controls


def monotonicity_cases(t, rng):
    """Bounds are monotone in every error input and, for w >= 0, in w."""
    for _ in range(200):
        er, ej, w = (F(rng.randint(0, 30), rng.randint(1, 9)) for _ in range(3))
        de, dw = F(rng.randint(1, 9), rng.randint(1, 9)), F(rng.randint(1, 9), rng.randint(1, 9))
        b = contrast_bound(er, ej, w)
        t.check('monotonicity', contrast_bound(er + de, ej, w) >= b and
                contrast_bound(er, ej + de, w) >= b and contrast_bound(er, ej, w + dw) >= b)
        tau, wmax = F(rng.randint(0, 30), 3), F(rng.randint(0, 50), 2)
        c0, c1 = w_cap(er, ej, tau, wmax), w_cap(er, ej + de, tau, wmax)
        if c0 is not None:  # a larger error never admits a larger w
            t.check('monotonicity', c1 is not None and c1 <= c0)
        l, eta = F(rng.randint(0, 20), 7), F(rng.randint(0, 9), 11)
        p = propagate(er, [Step(l, (eta,), True)] * 3)[1]
        q1 = propagate(er + de, [Step(l + dw, (eta + de,), True)] * 3)[1]
        t.check('monotonicity', all(x <= y for x, y in zip(p, q1)))


def sqrt_lower(x, digits=40):
    """Wrong-direction rounding (negative control only): a value <= sqrt(x)."""
    u = sqrt_upper(x, digits)
    return u if u * u == x else u - F(1, x.denominator * 10 ** digits)


def head_cases(t, rng):
    controls = {'head_min_row_norm': 0, 'head_sqrt_rounded_down': 0}
    for _ in range(100):  # near tight (up to rational rounding): error parallel to the largest row
        d, k = rng.randint(2, 4), rng.randint(2, 4)
        w = [rvec(rng, d) for _ in range(k)]
        top = max(w, key=lambda r: sum(a * a for a in r))
        if all(a == 0 for a in top):
            continue
        tt = F(rng.randint(1, 9), rng.randint(1, 50))
        delta = [tt * a for a in top]
        n2 = sum(a * a for a in delta)
        actual = max(abs(sum(a * b for a, b in zip(r, delta))) for r in w)
        t.check('head_bound', actual <= head_logit_bound(w, sqrt_upper(n2)))
        rows = [sum(a * a for a in r) for r in w]
        controls['head_min_row_norm'] += actual > sqrt_upper(min(rows)) * sqrt_upper(n2)
        controls['head_sqrt_rounded_down'] += actual > sqrt_lower(max(rows)) * sqrt_lower(n2)
    for _ in range(150):
        d, k = rng.randint(1, 5), rng.randint(1, 5)
        w = [rvec(rng, d) for _ in range(k)]
        h = rvec(rng, d); ht = add(h, rvec(rng, d, 1))
        e2 = sqrt_upper(sum((x - y) ** 2 for x, y in zip(ht, h)))
        actual = linf(matvec(w, ht), matvec(w, h))
        t.check('head_bound', actual <= head_logit_bound(w, e2))
    for x in (F(2), F(1, 3), F(10) ** 40 + 1, F(1, 10 ** 50), F(49, 4)):
        u = sqrt_upper(x)
        t.check('sqrt_upper', u * u >= x and (u - F(1, 10 ** 40)) ** 2 <= x)
    return controls


def argmax_cases(t, rng):
    """Margin > 2 eps implies agreement with the exact contrast reference."""
    controls = {'margin_gt_eps': 0, 'margin_ge_2eps': 0}
    for trial in range(400):
        n = rng.randint(1, 6)
        lr, lj = rvec(rng, n), rvec(rng, n)
        w = WS[trial % 4]                       # w >= 0
        er, ej = F(rng.randint(0, 4), 8), F(rng.randint(0, 4), 8)
        eps = contrast_bound(er, ej, w)
        exact = contrast(lr, lj, w)
        ref = max(range(n), key=lambda i: exact[i])
        if n > 1 and trial % 2 == 1:  # plant a near tie: gap in [0, 4 eps] around 2 eps
            other = (ref + 1) % n
            gap = F(rng.randint(0, 16), 4) * eps if eps else F(rng.randint(0, 2), 10 ** 9)
            lr[other] = (exact[ref] - gap + w * lj[other]) / (1 + w)
            exact = contrast(lr, lj, w)
            ref = max(range(n), key=lambda i: exact[i])
            t.note('argmax_near_tie')
        if trial % 3 == 0:   # adversarial: lift a runner-up by eps, lower the top by eps
            approx = [x - eps if i == ref else x + eps for i, x in enumerate(exact)]
        else:
            approx = [x + F(rng.randint(-8, 8), 8) * eps for x in exact]
        got = certified_argmax(approx, eps)
        if got is None:
            t.note('argmax_abstained')
        else:
            t.note('argmax_certified')
            t.check('argmax', exact[got] == max(exact) and all(
                exact[got] > exact[i] for i in range(n) if i != got))
    # Strictness: margin exactly 2 eps admits an exact tie (a ">= 2 eps" rule
    # would certify it), and a "> eps" rule admits a flip.
    eps = F(1, 4)
    tie_exact, tie_approx = [F(1), F(1)], [F(5, 4), F(3, 4)]
    t.check('argmax_boundary', certified_argmax(tie_approx, eps) is None)
    if linf(tie_approx, tie_exact) <= eps and tie_approx[0] - tie_approx[1] >= 2 * eps:
        controls['margin_ge_2eps'] += tie_exact[0] == tie_exact[1]
    flip_exact, flip_approx = [F(0), F(1, 8)], [F(1, 4), F(-1, 8)]
    t.check('argmax_boundary', certified_argmax(flip_approx, eps) is None)
    if linf(flip_approx, flip_exact) <= eps and flip_approx[0] - flip_approx[1] > eps:
        controls['margin_gt_eps'] += flip_exact[0] < flip_exact[1]
    t.check('argmax_boundary', certified_argmax([F(3)], F(10) ** 9) == 0)
    return controls


def negative_examples(rng):
    """Where the stated bound must not be claimed; each shows the failure."""
    out = {}
    # 1. Nonlinear F(h)=h^2 is 2-Lipschitz on [-1, 1]; the approximate state
    # leaves that domain, so the domain-proven condition fails.
    h, ht = F(1), F(3, 2)
    status, b = propagate(ht - h, [Step(2, (), domain_proven=False)])
    out['lipschitz_outside_domain'] = {'status': status, 'bound': str(b[0]),
                                       'actual': str(abs(ht * ht - h * h)),
                                       'exceeds': abs(ht * ht - h * h) > b[0]}
    # 2. Normalization near zero: h/|h| is not Lipschitz at 0; a tiny state
    # error flips the sign and the output error is 2.
    h, ht = F(1, 10 ** 9), F(-1, 10 ** 9)
    sampled_l = F(1)  # slope seen on calibration states with |h| >= 1
    status, b = propagate(abs(ht - h), [Step(sampled_l, (), domain_proven=False)])
    norm = lambda x: x / abs(x)
    actual = abs(norm(ht) - norm(h))
    out['normalization_near_zero'] = {'status': status, 'bound': str(b[0]), 'actual': str(actual),
                                      'exceeds': actual > b[0]}
    # 3. Discrete route switch: branch on the sign changes the map.
    route = lambda x: 3 * x + 5 if x >= 0 else -x
    h, ht = F(0), F(-1, 100)
    status, b = propagate(abs(ht - h), [Step(3, (), True, route_switch=True)])
    actual = abs(route(ht) - route(h))
    out['route_switch'] = {'status': status, 'bound': str(b[0]), 'actual': str(actual),
                           'exceeds': actual > b[0]}
    # 4. Finite precision: float32 execution with zero real-arithmetic error
    # still has a rounding residual not covered by E_CD = 0.
    hr, hj, w = [F(1, 3), F(2, 7)], [F(1, 5), F(-3, 11)], F(7, 3)
    ref = contrast(hr, hj, w)
    f32 = lambda v: np.asarray([float(x) for x in v], dtype=np.float32)
    fl = (np.float32(1) + np.float32(float(w))) * f32(hr) - np.float32(float(w)) * f32(hj)
    resid = linf([F(float(x)) for x in fl], ref)
    # status assigned here: a float residual without a finite-precision bound
    out['float32_rounding'] = {'status': HEURISTIC, 'real_bound': '0', 'residual': str(resid),
                               'exceeds': resid > 0}
    # 5. Illustration (conclusion holds by construction; status assigned here).
    # Distribution shift: eps calibrated as the max observed residual on
    # calibration inputs is a sampled residual, not a bound; test inputs exceed it.
    cal = [abs(F(x, 100)) for x in range(-10, 11)]          # |error| <= 1/10 observed
    test = [F(1, 10) + F(k, 1000) for k in range(1, 6)]     # shifted inputs
    eps_hat = max(cal)
    out['distribution_shift'] = {'status': HEURISTIC, 'calibrated_eps': str(eps_hat),
                                 'test_max': str(max(test)), 'exceeds': max(test) > eps_hat}
    # 6. Illustration by construction. Correctness is not implied: certified agreement with a dense contrast
    # whose argmax is a wrong candidate.
    lr, lj, label = [F(3), F(1)], [F(1), F(2)], 1
    cd = contrast(lr, lj, 1)
    pick = certified_argmax(cd, F(1, 10))
    out['agreement_not_correctness'] = {'certified_index': pick, 'label': label,
                                        'exceeds': pick is not None and pick != label}
    # 7. Changed candidate sets. A length change is rejected by the vector
    # functions; a same-length reorder is NOT visible in the logits (the
    # reference argmax index then names a different candidate) and is only
    # caught by checking ids with same_candidates.
    def rejected(fn):
        try:
            fn()
            return False
        except ValueError:
            return True
    out['changed_length_rejected'] = rejected(lambda: linf([F(1), F(2)], [F(1), F(2), F(3)]))
    ref_ids, ref_l = ('a', 'b'), [F(3), F(0)]
    new_ids, new_l = ('b', 'a'), [F(0), F(3)]   # same logits per candidate, reordered
    pick = certified_argmax(new_l, F(1, 10))
    out['reorder_without_ids'] = {'exceeds': ref_ids[pick] != new_ids[pick],
                                  'ids_check_rejects': rejected(lambda: same_candidates(ref_ids, new_ids))}
    out['unordered_container_rejected'] = rejected(lambda: certified_argmax({F(1), F(2)}, 0))
    return out


def rejection_cases(t):
    bad = [float('nan'), float('inf'), float('-inf'), True, '1', None, complex(1, 0)]
    for x in bad:
        for fn in (lambda v: contrast_bound(v, 0, 1), lambda v: w_cap(0, 0, v, 1),
                   lambda v: certified_argmax([v, 0], 0)):
            try:
                fn(x)
                ok = False
            except ValueError:
                ok = True
            t.check('rejects_nonfinite_or_nonreal', ok)
    for fn in (lambda: contrast_bound(-1, 0, 0), lambda: w_cap(0, -F(1, 10 ** 40), 1, 1),
               lambda: certified_argmax([1], -1), lambda: certified_argmax([], 0)):
        try:
            fn()
            ok = False
        except ValueError:
            ok = True
        t.check('rejects_negative_or_empty', ok)


def policies(rng):
    """Toy comparison on one exact model: no contrast, fixed w, capped w, dense refresh.

    Synthetic exact-rational toy, not a trained model; cost counts rational
    bound evaluations and dense recomputations, not wall time. ``certified``
    means certified argmax agreement with the exact contrast at the w used;
    ``within_tau`` means the state-error bound of that w is <= tau;
    ``agree_dense_wmax`` compares the pick with the exact contrast at w_max.
    For capped_w/adaptive_w, within_tau == requests holds by construction of
    w_cap (and dense recomputes count as error 0); it is a consistency check,
    not evidence. m_0 = 4 is fixed here, not tuned.
    """
    w_max, tau, fixed, m0 = F(2), F(1, 2), F(2), F(4)
    keys = ('no_contrast', 'fixed_w', 'margin_w', 'capped_w', 'adaptive_w', 'dense_refresh')
    rows = {k: {'requests': 0, 'certified': 0, 'within_tau': 0, 'agree_dense_wmax': 0,
                'bound_evals': 0, 'dense_recomputes': 0} for k in keys}
    for _ in range(200):
        n = rng.randint(2, 5)
        lr, lj = rvec(rng, n), rvec(rng, n)
        er, ej = F(rng.randint(0, 12), 20), F(rng.randint(0, 6), 20)
        dr = scale_to(rng, n, er, 'linf') if er else [F(0)] * n
        dj = scale_to(rng, n, ej, 'linf') if ej else [F(0)] * n
        dense = contrast(lr, lj, w_max)
        dense_top = max(range(n), key=lambda i: dense[i])
        for name in keys:
            row = rows[name]; row['requests'] += 1
            w = {'no_contrast': F(0), 'fixed_w': fixed}.get(name)
            if name == 'margin_w' or name == 'adaptive_w':
                # w_margin from the approximate reference logits (inference-time only)
                lt = sorted(add(lr, dr), reverse=True)
                w = w_max * max(F(0), 1 - (lt[0] - lt[1]) / m0)
            if name == 'capped_w':
                w = w_cap(er, ej, tau, w_max); row['bound_evals'] += 1
            if name == 'adaptive_w':
                cap = w_cap(er, ej, tau, w_max); row['bound_evals'] += 1
                w = None if cap is None else min(w, cap)
            if name == 'dense_refresh' or w is None:
                # exact dense recomputation (error 0, so agreement is exact); for the
                # bounded policies this is the fallback when no w is certified
                row['dense_recomputes'] += 1
                pick, cert, bound = dense_top, True, F(0)
            else:
                approx = contrast(add(lr, dr), add(lj, dj), w)
                bound = contrast_bound(er, ej, w); row['bound_evals'] += 1
                pick = certified_argmax(approx, bound)
                cert = pick is not None
                if pick is None:
                    pick = max(range(n), key=lambda i: approx[i])
            row['certified'] += cert
            row['within_tau'] += bound <= tau
            row['agree_dense_wmax'] += pick == dense_top
    return rows


def run(seed=SEED):
    rng = random.Random(seed)
    t = Tally()
    controls = {}
    controls.update(contrast_cases(t, rng))
    controls.update(cap_cases(t, rng))
    controls.update(propagate_cases(t, rng))
    controls.update(head_cases(t, rng))
    monotonicity_cases(t, rng)
    controls.update(argmax_cases(t, rng))
    rejection_cases(t)
    neg = negative_examples(rng)
    total = sum(t.violations.values())
    return {
        'issue': 59,
        'arithmetic': 'fractions.Fraction (exact rational); floats appear only in the float32 negative example',
        'seed': seed,
        'cases': t.cases,
        'violations': t.violations,
        'total_cases': sum(t.cases.values()),
        'total_violations': total,
        'status': 'SUPPORTED' if total == 0 else 'REFUTED',
        'diagnostics': t.extra,
        'negative_controls_violated': controls,
        'negative_examples': neg,
        'policy_toy': policies(rng),
        'scope': ('real-arithmetic bounds on exactly represented inputs; argmax agreement is '
                  'with the dense contrast reference, not correctness; float execution needs '
                  'a separate finite-precision bound'),
    }


if __name__ == '__main__':
    print(json.dumps(run(), indent=2, sort_keys=True))
