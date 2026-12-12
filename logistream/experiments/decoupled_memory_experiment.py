"""Issue #57 (mathematical part): check the decoupled erase/write statements exactly.

Counts violations of the real-arithmetic statements of
docs/phase6-recurrent-research.md section 5 on a deterministic grid in exact
rational arithmetic (fractions.Fraction):

* e = w = beta reduces to transition_core.replay (exact formula; NumPy within
  a stated tolerance; bit-exactness on a dyadic case is a unit test only)
* S_t k = (alpha - e||k||^2) S_(t-1) k + w ||k||^2 v
* ||A||_2 = max(|alpha|, |alpha - e||k||^2|) for d_k >= 2, |alpha - e||k||^2|
  for d_k = 1, alpha for k = 0 (checked against an exact eigenvector
  certificate), and ||A||_2 <= alpha under 0 <= alpha <= 1, 0 <= e||k||^2 <= 2 alpha
* ||S_t||_F <= alpha_t ||S_(t-1)||_F + w_t ||v_t|| ||k_t|| (and the general
  form with ||A_t||_2), and the geometric / linear multi-step bounds
* (A,B) star (C,D) = (AC, BC+D): replay equivalence, associativity, tree fold
* the bounded-erase gate map, and the role-bank layout (b) as an embedded
  block transition

Negative controls are deliberately wrong statements that must be violated
on the same cases, so a zero count is not an insensitive checker. Negative
examples show where an assumption is required; they are reported separately
and are not violations, because the statement is not claimed there.

The #57 primary metric of section 9 (exact retrieval accuracy of trained
layout (a) versus the tied control) is a learning experiment and is NOT run
here, so #57's hypothesis status stays UNRESOLVED whatever these counts say.

Everything is synthetic and CPU only. Output: JSON on stdout, no timings.
"""
import json
import random
from fractions import Fraction as F

import numpy as np

from logistream.core import transition_core as tc
from logistream.core.certified_guidance import sqrt_upper
from logistream.core.decoupled_memory import (
    apply, bank_step, bounded_erase, compose, embedded_transition, eye, frob_sq, geometric_bound_holds,
    geometric_term, identity, injection_sq, key_readout, madd, matmul, matvec, merge_banks,
    nonexpansive, parameter_counts, perp_basis, replay, role_gates, spectral_norm, split_banks,
    sq_norm, sqrt_eq, sqrt_le, step, step_bound_holds, summarize, transition, tree_summary,
    tied_gates, zeros)
from logistream.core.numeric_contract import check_contraction

SEED = 57
FLOAT_REL_TOL = 1e-9   # |float - exact| <= 1e-9 * max(1, max |exact entry|)
ALPHAS = [F(0), F(1, 4), F(1, 2), F(3, 4), F(1), F(5, 4)]
ERASE_RATIOS = [F(0), F(1, 2), F(1), F(2), F(3)]   # e ||k||^2 = ratio * alpha
WRITES = [F(0), F(1, 3), F(1, 2), F(1)]
KEYS = {
    1: [[F(0)], [F(1)], [F(1, 2)], [F(2)], [F(1, 10)]],
    2: [[F(0), F(0)], [F(1), F(0)], [F(3, 5), F(4, 5)], [F(1), F(1)], [F(1, 2), F(-1)],
        [F(2), F(1)], [F(1, 10), F(0)]],
    3: [[F(0)] * 3, [F(1), F(0), F(0)], [F(2, 3), F(1, 3), F(2, 3)], [F(1), F(-1), F(2)],
        [F(0), F(1, 2), F(1, 2)]],
}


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


def rq(rng, lo=-4, hi=4, dens=(1, 2, 3, 4, 5)):
    return F(rng.randint(lo, hi), rng.choice(dens))


def rvec(rng, d):
    return [rq(rng) for _ in range(d)]


def rmat(rng, r, c):
    return [rvec(rng, c) for _ in range(r)]


def rkey(rng, d):
    return list(rng.choice(KEYS[d])) if rng.random() < .7 else rvec(rng, d)


def erase_for(rng, alpha, k, contractive):
    """An erase gate e: relative to 2 alpha (incl. the boundary) or absolute."""
    kk = sq_norm(k)
    ratios = ERASE_RATIOS[:4] if contractive else ERASE_RATIOS
    if kk and rng.random() < .8:
        return rng.choice(ratios) * alpha / kk
    return F(0) if contractive and kk else rng.choice([F(0), F(1, 3), F(2)])


def exact_tc_step(s, a, b, k, v):
    """transition_core.replay's own formula a s + b (v - s k) k^T, in exact arithmetic."""
    sk = matvec(s, k)
    return [[a * s[i][j] + b * (v[i] - sk[i]) * k[j] for j in range(len(k))] for i in range(len(v))]


def float_close(exact, approx):
    ex = np.asarray([[float(x) for x in r] for r in exact])
    return bool(np.all(np.abs(ex - approx) <= FLOAT_REL_TOL * max(1.0, float(np.max(np.abs(ex))))))


def float_exact(exact, approx):
    return all(F(float(y)) == x for r, s in zip(exact, np.asarray(approx)) for x, y in zip(r, s))


def to_np(events, s0):
    keys = np.asarray([[float(x) for x in ev[3]] for ev in events])
    vals = np.asarray([[float(x) for x in ev[4]] for ev in events])
    al = np.asarray([float(ev[0]) for ev in events])
    be = np.asarray([float(ev[1]) for ev in events])
    return keys, vals, al, be, np.asarray([[float(x) for x in r] for r in s0])


# ------------------------------------------------------------------ norms

def certified_spectrum(alpha, e, k):
    """Eigenvalues of A = alpha I - e k k^T from exact eigenvector equations.

    Returns the eigenvalues if A is symmetric, A k = (alpha - e||k||^2) k and
    A u = alpha u on an exact basis of k-perp (d_k vectors in total), else None.
    """
    a, _ = transition(alpha, e, 0, k, [0])
    d = len(k)
    if any(a[i][j] != a[j][i] for i in range(d) for j in range(d)):
        return None
    eig, vecs = [], []
    if sq_norm(k):
        lam = alpha - e * sq_norm(k)
        if matvec(a, k) != [lam * x for x in k]:
            return None
        eig.append(lam); vecs.append(k)
    for u in perp_basis(k):
        if matvec(a, u) != [alpha * x for x in u]:
            return None
        eig.append(alpha); vecs.append(u)
    return (eig, vecs) if len(eig) == d else None


def spectral_cases(t):
    """Closed-form ||A||_2 against the exact spectrum, on the full gate grid."""
    controls = {'dk1_with_perp_eigenvalue': 0, 'drop_absolute_value': 0}
    for d, keys in KEYS.items():
        for k in keys:
            kk = sq_norm(k)
            erases = sorted(({r * a / kk for r in ERASE_RATIOS for a in ALPHAS} if kk else set())
                            | {F(0), F(1, 3), F(2)})
            for alpha in ALPHAS:
                for e in erases:
                    spec = certified_spectrum(alpha, e, k)
                    t.check('spectrum_certificate', spec is not None)
                    if spec is None:
                        continue
                    eig, vecs = spec
                    true = max(abs(x) for x in eig)
                    n = spectral_norm(alpha, e, k)
                    t.check('spectral_norm_formula', n == true)
                    a, _ = transition(alpha, e, 0, k, [0])
                    # ||A x||^2 <= ||A||^2 ||x||^2 on probes, with equality on an eigenvector
                    probes = vecs + [[F(1)] * d] + [[F(i == j) for j in range(d)] for i in range(d)]
                    t.check('rayleigh', all(sq_norm(matvec(a, x)) <= n * n * sq_norm(x) for x in probes))
                    t.check('norm_attained', any(sq_norm(matvec(a, x)) == n * n * sq_norm(x)
                                                 for x in vecs))
                    if kk == 0:
                        t.note('zero_key'); t.check('zero_key_is_alpha_identity', a == eye(d, alpha))
                    if alpha == 0:
                        t.note('alpha_zero')
                    if nonexpansive(alpha, e, k):
                        t.note('nonexpansive_steps')
                        t.check('nonexpansive_norm_le_alpha', n <= alpha)
                        if kk and e * kk == 2 * alpha and alpha > 0:
                            t.note('erase_at_2alpha_boundary')
                            t.check('boundary_norm_equals_alpha', n == alpha)
                    else:
                        t.note('outside_nonexpansive_condition')
                        if n > alpha:
                            t.note('norm_exceeds_alpha')
                        if n > 1:
                            t.note('noncontractive_steps')
                    if d == 1:
                        controls['dk1_with_perp_eigenvalue'] += max(abs(alpha), abs(alpha - e * kk)) != true
                    controls['drop_absolute_value'] += max(alpha, alpha - e * kk) != true
    return controls


# ------------------------------------------------------------ trajectories

def trajectory(rng, kind):
    d_k, d_v = rng.randint(1, 3), rng.randint(1, 2)
    n = rng.randint(1, 8)
    s0 = zeros(d_v, d_k) if rng.random() < .2 else rmat(rng, d_v, d_k)
    events = []
    for _ in range(n):
        k, v = rkey(rng, d_k), rvec(rng, d_v)
        contractive = kind != 'free'
        alpha = rng.choice(ALPHAS[:5] if contractive else ALPHAS)
        e = erase_for(rng, alpha, k, contractive)
        if kind == 'tied':
            w = e if rng.random() < .8 else F(0)
            e = w
        else:
            w = rng.choice(WRITES)
        events.append((alpha, e, w, k, v))
    return d_k, d_v, s0, events


def trajectory_cases(t, rng):
    controls = {'alpha_without_condition': 0, 'drop_injection': 0, 'swap_composition_order': 0}
    for trial in range(360):
        kind = ('tied', 'contractive', 'free')[trial % 3]
        d_k, d_v, s0, events = trajectory(rng, kind)
        states = replay(s0, events)
        prev = s0
        for (alpha, e, w, k, v), new in zip(events, states):
            lhs, rhs = key_readout(prev, alpha, e, w, k, v)
            t.check('key_readout_identity', lhs == rhs)
            if all(x == 1 for x in (alpha, e, w)) and sq_norm(k) == 1:
                t.note('unit_key_overwrite'); t.check('unit_key_overwrite_exact', lhs == v)
            n = spectral_norm(alpha, e, k)
            t.check('frobenius_step_general', step_bound_holds(prev, new, n, w, v, k))
            if sqrt_eq(frob_sq(new), n, frob_sq(prev), 1, injection_sq(w, v, k)):
                t.note('frobenius_step_tight')
            if nonexpansive(alpha, e, k):
                t.check('frobenius_step_alpha', step_bound_holds(prev, new, alpha, w, v, k))
            else:
                controls['alpha_without_condition'] += not step_bound_holds(prev, new, alpha, w, v, k)
            controls['drop_injection'] += not step_bound_holds(prev, new, n, 0, v, k)
            if kind == 'tied':
                t.check('tied_equals_transition_core_formula', new == exact_tc_step(prev, alpha, e, k, v))
            prev = new
        # composition: summaries replay the same final state, in any bracketing
        summ = summarize(events, d_k, d_v)
        t.check('summary_apply_equals_replay', apply(summ, s0) == states[-1])
        t.check('tree_fold_equals_left_fold', tree_summary(events, d_k, d_v) == summ)
        if len(events) >= 2:  # (A,B) star (C,D) = (AC, BC+D) with the earlier piece on the left
            i = rng.randrange(1, len(events))
            x, y = summarize(events[:i], d_k, d_v), summarize(events[i:], d_k, d_v)
            t.check('split_compose_equals_replay', apply(compose(x, y), s0) == states[-1])
            t.check('split_compose_equals_prefix_then_suffix', apply(y, apply(x, s0)) == states[-1])
        if len(events) >= 3:
            i, j = sorted(rng.sample(range(1, len(events)), 2))
            x, y, z = (summarize(events[a:b], d_k, d_v) for a, b in ((0, i), (i, j), (j, len(events))))
            t.check('associativity', compose(compose(x, y), z) == compose(x, compose(y, z)))
            controls['swap_composition_order'] += apply(compose(compose(y, x), z), s0) != states[-1]
        if kind == 'tied':
            keys, vals, al, be, s = to_np(events, s0)
            t.check('numpy_replay_within_tol', float_close(states[-1], tc.replay(keys, vals, al, be, s)))
            g, r, c = tc.summarize(keys, vals, al, be)
            t.check('numpy_summary_within_tol', float_close(summ[0], r) and float_close(summ[1], c))
            gx = F(1)
            for ev in events:
                gx *= ev[0]
            t.check('numpy_decay_product_within_tol', float_close([[gx]], np.asarray([[g]])))
        else:
            t.note('decoupled_trajectories' if any(ev[1] != ev[2] for ev in events) else 'tied_by_chance')
    # unit keys with alpha = e = w = 1 overwrite exactly: S_t k = v from any S_(t-1)
    for d, keys in KEYS.items():
        for k in (k for k in keys if sq_norm(k) == 1):
            for _ in range(8):
                d_v = rng.randint(1, 2)
                v = rvec(rng, d_v)
                lhs, _ = key_readout(rmat(rng, d_v, d), 1, 1, 1, k, v)
                t.note('unit_key_overwrite'); t.check('unit_key_overwrite_exact', lhs == v)
    # identity is neutral on both sides
    for d_k in (1, 2, 3):
        for d_v in (1, 2):
            x = transition(F(1, 2), F(1, 3), F(1), rkey(rng, d_k), rvec(rng, d_v))
            t.check('identity_neutral', compose(identity(d_k, d_v), x) == x == compose(x, identity(d_k, d_v)))
    return controls


def geometric_cases(t, rng):
    """Multi-step bounds: rho^t ||S_0|| + C(1-rho^t)/(1-rho), and C t at rho = 1."""
    controls = {'single_injection': 0, 'no_injection': 0}
    for trial in range(200):
        rho = [F(0), F(1, 4), F(1, 2), F(3, 4), F(1)][trial % 5]
        d_k, d_v, s0, events = trajectory(rng, 'contractive')
        events = [(min(a, rho), e if nonexpansive(min(a, rho), e, k) else F(0), w, k, v)
                  for a, e, w, k, v in events]
        c = sqrt_upper(max(injection_sq(w, v, k) for _, _, w, k, v in events))  # rational C >= every write
        states = replay(s0, events)
        for step_no, st in enumerate(states, 1):
            t.check('geometric_bound', geometric_bound_holds(s0, st, rho, c, step_no))
            controls['no_injection'] += not sqrt_le(frob_sq(st), rho ** step_no, frob_sq(s0), 0, 0)
    # tight constructions: A = rho I, the same write every step, S_0 = 0
    for rho in (F(0), F(1, 4), F(1, 2), F(3, 4), F(1)):
        for k, v in (([F(3, 5), F(4, 5)], [F(1)]), ([F(1)], [F(6, 5), F(-8, 5)]), ([F(2, 3), F(1, 3), F(2, 3)], [F(3)])):
            c2 = injection_sq(1, v, k)
            c = sqrt_upper(c2)
            assert c * c == c2  # chosen so that C is rational
            states = replay(zeros(len(v), len(k)), [(rho, F(0), F(1), k, v)] * 12)
            for step_no, st in enumerate(states, 1):
                g = geometric_term(rho, c, step_no)
                t.check('geometric_tight', sqrt_eq(frob_sq(st), 0, 0, 1, g * g))
                if rho == 1:
                    t.check('linear_growth_exact', frob_sq(st) == (c * step_no) ** 2)
                controls['single_injection'] += not sqrt_le(frob_sq(st), 0, 0, 1, c * c)
    return controls


# ------------------------------------------------------------------ gates

def gate_cases(t):
    findings = {'tied_beta_gt_2alpha': 0, 'tied_key_norm_gt_1': 0, 'tied_rejected_by_check_contraction': 0,
                'tied_rejections_explained': 0, 'tied_cases': 0}
    for d, keys in KEYS.items():
        for k in keys:
            kk = sq_norm(k)
            for alpha in (F(0), F(1, 4), F(1, 2), F(1)):
                for s in (F(0), F(1, 3), F(1)):
                    for eps in (F(1, 100), F(1, 4), F(1)):
                        a, e, w = role_gates(alpha, s, F(1, 2), k, eps)
                        t.check('bounded_erase_range', 0 <= e * kk <= 2 * alpha)
                        t.check('bounded_erase_nonexpansive', nonexpansive(a, e, k) and
                                spectral_norm(a, e, k) <= a)
                        if kk >= eps:
                            t.check('bounded_erase_exact_value', e * kk == 2 * alpha * s)
                        elif alpha and s:
                            t.note('erase_weakened_small_key')
                            t.check('bounded_erase_weakened', e * kk < 2 * alpha * s)
                        a, b, b2 = tied_gates(alpha, s, k, eps)
                        t.check('tied_gate_range', b == b2 and 0 <= b * kk <= 2 * alpha)
                        findings['tied_cases'] += 1
                        too_big, long_key = b > 2 * a, kk > 1
                        findings['tied_beta_gt_2alpha'] += too_big
                        findings['tied_key_norm_gt_1'] += long_key
                        try:
                            check_contraction(np.asarray([float(a)]), np.asarray([float(b)]),
                                              np.asarray([float(kk) ** .5]))
                            rejected = False
                        except ValueError:
                            rejected = True
                        findings['tied_rejected_by_check_contraction'] += rejected
                        # consistency of the finding: rejected iff one of the two extra conditions fails
                        findings['tied_rejections_explained'] += rejected == (too_big or long_key)
    counts = parameter_counts(3, 8)
    t.check('parameter_counts', counts == {'layout_a': 3 * 3 * 9, 'tied': 2 * 9, 'constant_per_role': 9})
    return findings


# ------------------------------------------------------------------ banks

def bank_cases(t, rng):
    differs = 0
    for trial in range(150):
        n_roles, m, d_v = rng.randint(1, 3), rng.randint(1, 2), rng.randint(1, 2)
        d_k = n_roles * m
        s0 = rmat(rng, d_v, d_k)
        banks, shared = split_banks(s0, n_roles), s0
        t.check('bank_split_merge_roundtrip', merge_banks(banks) == s0)
        for _ in range(rng.randint(1, 6)):
            role = rng.randrange(n_roles)
            k, v = rkey(rng, m), rvec(rng, d_v)
            alpha = rng.choice(ALPHAS[:5])
            a, e, w = role_gates(alpha, rng.choice([F(0), F(1, 2), F(1)]), rng.choice(WRITES), k, F(1, 100))
            new = bank_step(banks, role, a, e, w, k, v)
            emb = embedded_transition(n_roles, role, a, e, w, k, v)
            t.check('bank_equals_embedded_block_step', merge_banks(new) == madd(matmul(merge_banks(banks), emb[0]), emb[1]))
            t.check('inactive_banks_unchanged', all(new[i] == banks[i] for i in range(n_roles) if i != role))
            t.check('active_bank_bound', step_bound_holds(banks[role], new[role], a, w, v, k))
            if n_roles > 1:
                # an inactive block basis vector is an exact eigenvector with eigenvalue 1
                other = (role + 1) % n_roles
                u = [F(i == other * m) for i in range(d_k)]
                t.check('inactive_block_eigenvalue_one', matvec(emb[0], u) == u)
            pad = [F(0)] * (role * m) + k + [F(0)] * ((n_roles - role - 1) * m)
            shared = step(shared, a, e, w, pad, v)
            banks = new
        t.check('equal_state_entries', len(merge_banks(banks)) * len(merge_banks(banks)[0]) == d_v * d_k)
        differs += merge_banks(banks) != shared
    t.note('layout_b_differs_from_shared_padded_key', differs)


# -------------------------------------------------------------- rejection

def rejected(fn):
    try:
        fn()
        return False
    except (ValueError, IndexError):
        return True


def rejection_cases(t):
    k, v, s = [F(1), F(0)], [F(1)], [[F(0), F(0)]]
    bad = [float('nan'), float('inf'), float('-inf'), True, np.bool_(False), complex(1, 0),
           np.complex128(1), '1', None]
    for x in bad:
        for fn in (lambda x=x: transition(x, 0, 0, k, v), lambda x=x: transition(1, x, 0, k, v),
                   lambda x=x: step(s, 1, 0, x, k, v), lambda x=x: spectral_norm(1, 0, [x, 0]),
                   lambda x=x: step([[x, 0]], 1, 0, 0, k, v), lambda x=x: bounded_erase(1, 1, k, x),
                   lambda x=x: bank_step(split_banks(s, 2), x, 1, 0, 0, [1], v)):
            t.check('rejects_nonfinite_or_nonreal', rejected(fn))
    for fn in (lambda: transition(-1, 0, 0, k, v), lambda: transition(1, -F(1, 10 ** 30), 0, k, v),
               lambda: step(s, 1, 0, -1, k, v), lambda: step(s, 1, 0, 0, [1], v),       # key/state width
               lambda: step(s, 1, 0, 0, k, [1, 2]), lambda: step([[0, 0], [0]], 1, 0, 0, k, v),
               lambda: transition(1, 0, 0, [], v), lambda: transition(1, 0, 0, {1, 2}, v),
               lambda: transition(1, 0, 0, 'ab', v), lambda: replay(s, [(1, 0, 0, k)]),
               lambda: replay(s, [(1, 0, 0, k, v), (1, 0, 0, [1, 0, 0], v)]),
               lambda: compose(transition(1, 0, 0, k, v), transition(1, 0, 0, [1], v)),
               lambda: bounded_erase(F(3, 2), 1, k, 1), lambda: bounded_erase(1, 2, k, 1),
               lambda: bounded_erase(1, 1, k, 0), lambda: split_banks([[0, 0, 0]], 2),
               lambda: bank_step(split_banks(s, 2), 2, 1, 0, 0, [1], v),
               lambda: bank_step(split_banks(s, 2), 0, 1, 0, 0, [1, 0], v),
               lambda: geometric_term(F(5, 4), 1, 1), lambda: geometric_term(1, 1, True),
               lambda: identity(0, 1), lambda: parameter_counts(True, 2)):
        t.check('rejects_invalid_input', rejected(fn))


# ------------------------------------------------------- negative examples

def negative_examples():
    """Where a statement is not claimed; each shows why the assumption matters."""
    out = {}
    one = F(1)
    # 1. Write-only gate (e = 0): non-orthogonal keys interfere; the delta rule
    # (e = w = 1) recovers the last write at its key.
    k1, k2, v1, v2 = [one, F(0)], [F(3, 5), F(4, 5)], [one], [F(-1)]
    wo = replay([[F(0), F(0)]], [(one, F(0), one, k1, v1), (one, F(0), one, k2, v2)])[-1]
    dr = replay([[F(0), F(0)]], [(one, one, one, k1, v1), (one, one, one, k2, v2)])[-1]
    out['write_only_interference'] = {'readout_k1': str(matvec(wo, k1)[0]), 'target_k1': str(v1[0]),
                                      'delta_rule_readout_k2': str(matvec(dr, k2)[0]),
                                      'exceeds': matvec(wo, k1) != v1 and matvec(dr, k2) == v2}
    # 2. Write-only repeat: the same key written twice accumulates 2 v.
    rep = replay([[F(0)]], [(one, F(0), one, [one], [one])] * 2)[-1]
    out['write_only_repeat'] = {'readout': str(rep[0][0]), 'target': '1', 'exceeds': rep[0][0] != 1}
    # 3. Erase beyond the condition (e||k||^2 > 2 alpha): ||A||_2 > alpha and the
    # alpha-recurrence fails.
    a, e, k = F(1, 2), F(3), [one]
    new = step([[one]], a, e, 0, k, [one])
    out['erase_beyond_2alpha'] = {'nonexpansive': nonexpansive(a, e, k), 'norm': str(spectral_norm(a, e, k)),
                                  'alpha': str(a), 'state_norm': str(abs(new[0][0])),
                                  'exceeds': not step_bound_holds([[one]], new, a, 0, [one], k)}
    # 4. d_k = 1: only the parallel eigenvalue; the d_k >= 2 formula overstates.
    out['dk1_formula'] = {'true_norm': str(spectral_norm(one, one, [one])),
                          'dk_ge_2_formula': str(max(one, abs(one - one))),
                          'exceeds': spectral_norm(one, one, [one]) != max(one, abs(one - one))}
    # 5. alpha = 1 and e = 0: exact linear growth C t, no uniform bound.
    st = replay([[F(0), F(0)]], [(one, F(0), one, [F(3, 5), F(4, 5)], [one])] * 10)[-1]
    out['alpha_one_linear_growth'] = {'steps': 10, 'C': '1', 'frobenius_sq': str(frob_sq(st)),
                                      'exceeds': frob_sq(st) > 1}
    # 6. Finite precision: float64 replay of non-dyadic inputs is not the exact state.
    events = [(F(1, 3), F(1, 7), F(1, 7), [F(1, 3), F(2, 3)], [F(1, 10)]),
              (F(5, 6), F(2, 9), F(2, 9), [F(3, 7), F(-1, 3)], [F(2, 3)])] * 3
    s0 = [[F(1, 3), F(-2, 7)]]
    exact = replay(s0, events)[-1]
    keys, vals, al, be, s = to_np(events, s0)
    fl = tc.replay(keys, vals, al, be, s)
    out['float_rounding'] = {'real_arithmetic_result_is_not_a_float_certificate': True,
                             'exceeds': not float_exact(exact, fl)}
    # 7. Contextual keys: if event 2's key is computed from S_1, editing event 1
    # invalidates the cached transition of event 2 (stale summary != replay).
    def ctx_key(s1):
        return [s1[0][0], s1[0][1]]
    s0 = [[F(1, 2), F(1, 4)]]
    e1 = (one, F(1, 2), F(1, 2), [one, F(0)], [one])
    cached = transition(F(1, 2), F(1, 4), F(1, 2), ctx_key(step(s0, *e1)), [F(-1)])
    e1b = (one, F(1, 2), F(1, 2), [one, F(0)], [F(3)])  # edited value of event 1
    s1b = step(s0, *e1b)
    stale = apply(cached, s1b)
    fresh = step(s1b, F(1, 2), F(1, 4), F(1, 2), ctx_key(s1b), [F(-1)])
    out['contextual_key_invalidation'] = {'exceeds': stale != fresh}
    # 8. Layout (b) never decays inactive banks: a bound with rho = max alpha
    # over the events fails for the merged state.
    banks = split_banks([[one, one]], 2)
    for _ in range(6):
        banks = bank_step(banks, 0, F(1, 2), F(0), F(0), [one], [F(0)])
    merged = merge_banks(banks)
    out['banks_no_global_decay'] = {'rho': '1/2', 'steps': 6, 'frobenius_sq': str(frob_sq(merged)),
                                    'exceeds': not geometric_bound_holds([[one, one]], merged, F(1, 2), 0, 6)}
    # 9. Order matters: composition is associative but not commutative.
    x = transition(one, one, one, [one, F(0)], [one])
    y = transition(F(1, 2), F(0), one, [F(3, 5), F(4, 5)], [F(2)])
    out['noncommutative'] = {'exceeds': compose(x, y) != compose(y, x)}
    return out


def spec_findings(gates):
    """Places where the section 5 text and the existing code disagree (not violations)."""
    k = [F(1, 2)]
    a, b, _ = tied_gates(1, 1, k, F(1, 100))
    long_key = [F(2), F(0)]
    a2, b2, _ = tied_gates(1, 1, long_key, F(1, 100))
    return {
        'tied_gate_vs_existing_check_contraction': {
            'counts': gates,
            'short_key': {'beta': str(b), 'beta_times_sq_norm': str(b * sq_norm(k)), 'two_alpha': str(2 * a),
                          'beta_le_2alpha': b <= 2 * a},
            'long_key': {'beta_times_sq_norm': str(b2 * sq_norm(long_key)), 'two_alpha': str(2 * a2),
                         'sq_norm': str(sq_norm(long_key))},
            'note': ('0 <= beta ||k||^2 <= 2 alpha holds, but numeric_contract.check_contraction also '
                     'requires beta <= 2 alpha and ||k|| <= 1 + 1e-12, so it rejects these tied gates'),
        },
    }


def run(seed=SEED):
    rng = random.Random(seed)
    t = Tally()
    controls = {}
    controls.update(spectral_cases(t))
    controls.update(trajectory_cases(t, rng))
    controls.update(geometric_cases(t, rng))
    gates = gate_cases(t)
    bank_cases(t, rng)
    rejection_cases(t)
    total = sum(t.violations.values())
    return {
        'issue': 57,
        'part': 'mathematical tests of the scalar decoupled erase/write rule (section 5); no learning',
        'arithmetic': ('fractions.Fraction (exact rational); float64 only in the NumPy agreement checks '
                       'and the float_rounding negative example'),
        'float_tolerance': '|float - exact| <= 1e-9 * max(1, max |exact entry|)',
        'seed': seed,
        'cases': t.cases,
        'violations': t.violations,
        'total_cases': sum(t.cases.values()),
        'total_violations': total,
        'math_status': 'NO_VIOLATIONS' if total == 0 else 'VIOLATIONS',
        'issue_57_status': 'UNRESOLVED (the section 9 primary retrieval comparison is not run here)',
        'diagnostics': t.extra,
        'negative_controls_violated': controls,
        'negative_examples': negative_examples(),
        'spec_findings': spec_findings(gates),
        'scope': ('real-arithmetic statements on exactly represented inputs; no gate is learned, no '
                  'channel-wise rule, no retrieval accuracy or performance claim, and float execution '
                  'needs a separate finite-precision bound'),
    }


if __name__ == '__main__':
    print(json.dumps(run(), indent=2, sort_keys=True))
