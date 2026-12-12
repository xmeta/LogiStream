import unittest
from fractions import Fraction as F

import numpy as np

from logistream.core import transition_core as tc
from logistream.core.decoupled_memory import (
    apply, bank_step, bounded_erase, compose, embedded_transition, frob_sq, geometric_bound_holds,
    geometric_term, identity, key_readout, madd, matmul, matvec, merge_banks, nonexpansive,
    parameter_counts, perp_basis, replay, role_gates, spectral_norm, split_banks, sqrt_eq, sqrt_le,
    step, step_bound_holds, summarize, tied_gates, transition, tree_summary)
from logistream.core.numeric_contract import check_contraction
from logistream.experiments.decoupled_memory_experiment import run

ONE, HALF = F(1), F(1, 2)


def to_np(m):
    return np.asarray([[float(x) for x in r] for r in m])


class RuleTests(unittest.TestCase):
    def test_transition_and_orientation(self):
        a, b = transition(F(3, 4), F(1, 2), 2, [1, 2], [F(1, 3)])
        self.assertEqual(a, [[F(3, 4) - HALF, -1], [-1, F(3, 4) - 2]])
        self.assertEqual(b, [[F(2, 3), F(4, 3)]])
        s = [[F(1), F(-1)]]                      # d_v = 1, d_k = 2: S_t = S A + B
        self.assertEqual(step(s, F(3, 4), HALF, 2, [1, 2], [F(1, 3)]), madd(matmul(s, a), b))

    def test_key_readout_and_overwrite(self):
        s, k, v = [[F(1, 3), F(2)], [F(-1), F(1, 5)]], [F(3, 5), F(4, 5)], [F(7), F(-2)]
        for alpha, e, w in ((1, 1, 1), (HALF, F(1, 3), 2), (0, 0, 1), (F(5, 4), 3, 0)):
            lhs, rhs = key_readout(s, alpha, e, w, k, v)
            self.assertEqual(lhs, rhs)
        self.assertEqual(key_readout(s, 1, 1, 1, k, v)[0], v)       # unit key, alpha = e = w = 1
        self.assertNotEqual(key_readout(s, 1, 0, 1, k, v)[0], v)    # write-only: no overwrite

    def test_write_only_interference(self):
        k1, k2 = [ONE, F(0)], [F(3, 5), F(4, 5)]
        wo = replay([[0, 0]], [(1, 0, 1, k1, [1]), (1, 0, 1, k2, [-1])])[-1]
        self.assertEqual(matvec(wo, k1), [F(2, 5)])
        dr = replay([[0, 0]], [(1, 1, 1, k1, [1]), (1, 1, 1, k2, [-1])])[-1]
        self.assertEqual(matvec(dr, k2), [F(-1)])

    def test_spectral_norm_cases(self):
        self.assertEqual(spectral_norm(1, 1, [1, 0]), 1)            # d_k >= 2 keeps alpha
        self.assertEqual(spectral_norm(1, 1, [1]), 0)               # d_k = 1: parallel only
        self.assertEqual(spectral_norm(HALF, 3, [0, 0]), HALF)      # k = 0: A = alpha I
        self.assertEqual(spectral_norm(HALF, 3, [0]), HALF)
        self.assertEqual(spectral_norm(HALF, 1, [1, 0]), HALF)      # e||k||^2 = 2 alpha
        self.assertEqual(spectral_norm(HALF, 3, [1, 0]), F(5, 2))   # beyond: > alpha
        self.assertEqual(spectral_norm(0, 0, [1, 1]), 0)            # alpha = 0
        self.assertEqual(spectral_norm(0, 1, [1, 1]), 2)
        self.assertTrue(nonexpansive(HALF, 1, [1, 0]))
        self.assertFalse(nonexpansive(HALF, 2, [1, 0]))
        self.assertFalse(nonexpansive(F(5, 4), 0, [1]))
        self.assertFalse(nonexpansive(0, 1, [1]))

    def test_perp_basis_is_exact_eigenbasis(self):
        k = [ONE, F(-1), F(2)]
        basis = perp_basis(k)
        self.assertEqual(len(basis), 2)
        a, _ = transition(F(3, 4), F(1, 5), 0, k, [0])
        for u in basis:
            self.assertEqual(sum(x * y for x, y in zip(u, k)), 0)
            self.assertEqual(matvec(a, u), [F(3, 4) * x for x in u])
        self.assertEqual(matvec(a, k), [(F(3, 4) - F(6, 5)) * x for x in k])
        self.assertEqual(len(perp_basis([0, 0])), 2)
        self.assertEqual(perp_basis([F(2)]), [])

    def test_sqrt_decisions(self):
        self.assertTrue(sqrt_le(25, 1, 9, 1, 4))           # 5 <= 3 + 2
        self.assertTrue(sqrt_eq(25, 1, 9, 1, 4))
        self.assertFalse(sqrt_le(F(2501, 100), 1, 9, 1, 4))
        self.assertTrue(sqrt_le(2, 1, 1, 1, 1))            # sqrt2 <= 2
        self.assertFalse(sqrt_eq(2, 1, 1, 1, 1))
        self.assertFalse(sqrt_le(4, 1, 1, 0, 0))
        with self.assertRaises(ValueError):
            sqrt_le(-1, 1, 1, 1, 1)

    def test_frobenius_recurrence(self):
        prev = [[ONE, F(0)]]
        new = step(prev, HALF, 1, 1, [1, 0], [3])              # e||k||^2 = 2 alpha
        self.assertTrue(step_bound_holds(prev, new, HALF, 1, [3], [1, 0]))
        bad = step(prev, HALF, 3, 0, [1, 0], [0])              # outside the condition
        self.assertFalse(step_bound_holds(prev, bad, HALF, 0, [0], [1, 0]))
        self.assertTrue(step_bound_holds(prev, bad, spectral_norm(HALF, 3, [1, 0]), 0, [0], [1, 0]))

    def test_geometric_and_linear_bounds(self):
        k, v = [F(3, 5), F(4, 5)], [ONE]
        for rho in (F(0), F(1, 4), HALF, ONE):
            states = replay([[0, 0]], [(rho, 0, 1, k, v)] * 7)
            for t, st in enumerate(states, 1):
                g = geometric_term(rho, 1, t)
                self.assertTrue(sqrt_eq(frob_sq(st), 0, 0, 1, g * g))   # tight
                self.assertTrue(geometric_bound_holds([[0, 0]], st, rho, 1, t))
        self.assertEqual(geometric_term(1, 3, 5), 15)
        self.assertEqual(geometric_term(HALF, 1, 3), F(7, 4))
        s0 = [[F(3), F(4)]]
        st = replay(s0, [(HALF, 0, 0, k, v)] * 3)[-1]
        self.assertTrue(geometric_bound_holds(s0, st, HALF, 0, 3))
        self.assertFalse(geometric_bound_holds(s0, st, F(1, 4), 0, 3))
        with self.assertRaises(ValueError):
            geometric_term(F(5, 4), 1, 2)


class CompositionTests(unittest.TestCase):
    EVENTS = [(HALF, F(1, 3), 1, [1, 2], [F(1, 3), 0]), (1, 0, F(1, 2), [F(3, 5), F(4, 5)], [1, -1]),
              (F(1, 4), 2, 0, [0, 0], [5, 5]), (F(3, 4), F(1, 5), 2, [-1, 1], [0, 1]),
              (0, 0, 1, [2, 1], [1, 2])]

    def test_compose_replay_tree_associativity(self):
        s0 = [[F(1), F(-2)], [F(1, 7), F(3)]]
        summ = summarize(self.EVENTS, 2, 2)
        self.assertEqual(apply(summ, s0), replay(s0, self.EVENTS)[-1])
        self.assertEqual(tree_summary(self.EVENTS, 2, 2), summ)
        x, y, z = (summarize(self.EVENTS[a:b], 2, 2) for a, b in ((0, 2), (2, 3), (3, 5)))
        self.assertEqual(compose(compose(x, y), z), compose(x, compose(y, z)))
        self.assertNotEqual(compose(x, y), compose(y, x))
        i = identity(2, 2)
        self.assertEqual(compose(i, x), x)
        self.assertEqual(compose(x, i), x)
        self.assertEqual(summarize([], 2, 2), i)
        self.assertEqual(tree_summary([], 2, 2), i)

    def test_tied_reduces_to_transition_core(self):
        events = [(a, b, b, k, v) for a, b, _, k, v in self.EVENTS]
        s0 = [[F(1, 3), F(-2)], [F(1, 7), F(3, 2)]]
        keys = np.asarray([[float(x) for x in ev[3]] for ev in events], dtype=float)
        vals = np.asarray([[float(x) for x in ev[4]] for ev in events], dtype=float)
        al = np.asarray([float(ev[0]) for ev in events]); be = np.asarray([float(ev[1]) for ev in events])
        exact = replay(s0, events)[-1]
        np.testing.assert_allclose(tc.replay(keys, vals, al, be, to_np(s0)), to_np(exact), rtol=0, atol=1e-9)
        g, r, c = tc.summarize(keys, vals, al, be)
        a, b = summarize(events, 2, 2)
        np.testing.assert_allclose(r, to_np(a), rtol=0, atol=1e-9)
        np.testing.assert_allclose(c, to_np(b), rtol=0, atol=1e-9)
        self.assertEqual(g, float(np.prod(al)))
        left, right = tc.summarize(keys[:2], vals[:2], al[:2], be[:2]), tc.summarize(keys[2:], vals[2:], al[2:], be[2:])
        _, r2, c2 = tc.compose(left, right)
        mine = compose(summarize(events[:2], 2, 2), summarize(events[2:], 2, 2))
        np.testing.assert_allclose(r2, to_np(mine[0]), rtol=0, atol=1e-9)
        np.testing.assert_allclose(c2, to_np(mine[1]), rtol=0, atol=1e-9)

    def test_tied_dyadic_bit_exact(self):
        events = [(HALF, F(1, 4), F(1, 4), [1, 0], [2]), (1, HALF, HALF, [0, 1], [-1]),
                  (F(3, 4), F(1, 2), F(1, 2), [1, 1], [1])]
        s0 = [[F(1, 2), F(-1, 4)]]
        keys = np.asarray([[float(x) for x in ev[3]] for ev in events])
        vals = np.asarray([[float(x) for x in ev[4]] for ev in events])
        out = tc.replay(keys, vals, np.asarray([float(e[0]) for e in events]),
                        np.asarray([float(e[1]) for e in events]), to_np(s0))
        self.assertEqual([[F(float(x)) for x in r] for r in out], replay(s0, events)[-1])


class GateAndBankTests(unittest.TestCase):
    def test_bounded_erase(self):
        k = [F(3, 5), F(4, 5)]
        self.assertEqual(bounded_erase(HALF, 1, k, F(1, 100)), 1)      # e||k||^2 = 2 alpha
        small = [F(1, 10)]
        e = bounded_erase(1, 1, small, F(1, 4))
        self.assertEqual(e * F(1, 100), F(2, 25))                       # weakened below 2 alpha
        self.assertEqual(bounded_erase(1, 1, [0, 0], F(1, 4)), 8)       # k = 0: harmless
        self.assertEqual(role_gates(HALF, HALF, F(1, 3), k, 1), (HALF, HALF, F(1, 3)))
        for bad in ((F(3, 2), 1, k, 1), (1, F(3, 2), k, 1), (1, 1, k, 0), (1, 1, k, -1)):
            with self.assertRaises(ValueError):
                bounded_erase(*bad)
        self.assertEqual(parameter_counts(2, 4), {'layout_a': 30, 'tied': 10, 'constant_per_role': 6})

    def test_tied_gate_rejected_by_existing_contraction_check(self):
        for key in ([HALF], [F(2), F(0)]):
            a, b, w = tied_gates(1, 1, key, F(1, 100))
            kk = sum(x * x for x in key)
            self.assertEqual(b, w)
            self.assertEqual(b * kk, 2 * a)                              # the section 5 bound holds
            with self.assertRaises(ValueError):                          # ... the existing check rejects
                check_contraction(np.asarray([float(a)]), np.asarray([float(b)]),
                                  np.asarray([float(kk) ** .5]))

    def test_banks(self):
        s0 = [[F(1), F(2), F(3), F(4)]]
        banks = split_banks(s0, 2)
        self.assertEqual(banks, [[[1, 2]], [[3, 4]]])
        self.assertEqual(merge_banks(banks), s0)
        new = bank_step(banks, 1, HALF, 1, 1, [1, 0], [5])
        self.assertEqual(new[0], banks[0])
        self.assertEqual(new[1], step(banks[1], HALF, 1, 1, [1, 0], [5]))
        a, b = embedded_transition(2, 1, HALF, 1, 1, [1, 0], [5])
        self.assertEqual(merge_banks(new), madd(matmul(s0, a), b))
        self.assertEqual(matvec(a, [1, 0, 0, 0]), [1, 0, 0, 0])          # inactive bank: eigenvalue 1
        with self.assertRaises(ValueError):
            split_banks([[1, 2, 3]], 2)
        for bad_role in (2, -1, True, 1.0, np.bool_(True)):
            with self.assertRaises((ValueError, IndexError)):
                bank_step(banks, bad_role, 1, 0, 0, [1, 0], [1])
        with self.assertRaises(ValueError):
            bank_step(banks, 0, 1, 0, 0, [1, 0, 0], [1])                 # key wider than the bank


class InputTests(unittest.TestCase):
    def test_rejects_nonfinite_nonreal_and_shapes(self):
        k, v, s = [1, 0], [1], [[0, 0]]
        for bad in (float('nan'), float('inf'), True, np.bool_(True), complex(1, 0), np.complex64(1), '1', None):
            for fn in (lambda: transition(bad, 0, 0, k, v), lambda: transition(1, bad, 0, k, v),
                       lambda: transition(1, 0, bad, k, v), lambda: transition(1, 0, 0, [bad, 0], v),
                       lambda: step([[bad, 0]], 1, 0, 0, k, v)):
                with self.assertRaises(ValueError):
                    fn()
        for fn in (lambda: transition(-1, 0, 0, k, v), lambda: transition(1, -1, 0, k, v),
                   lambda: step(s, 1, 0, 0, [1], v), lambda: step(s, 1, 0, 0, k, [1, 2]),
                   lambda: step([[0, 0], [0]], 1, 0, 0, k, v), lambda: transition(1, 0, 0, [], v),
                   lambda: transition(1, 0, 0, {1, 2}, v), lambda: transition(1, 0, 0, {0: 1}, v),
                   lambda: replay(s, [(1, 0, 0, k)]), lambda: replay(s, 'abcde'),
                   lambda: compose(transition(1, 0, 0, k, v), transition(1, 0, 0, [1], v)),
                   lambda: compose(([[1]],), ([[1]], [[0]])), lambda: identity(0, 1),
                   lambda: geometric_term(1, 1, True), lambda: geometric_term(1, 1, -1)):
            with self.assertRaises(ValueError):
                fn()
        self.assertEqual(transition(0.5, 0, 0, np.asarray([1.0]), [np.float32(0.25)])[1], [[0]])
        self.assertEqual(spectral_norm(np.int64(1), 0.25, np.asarray([2, 0])), 1)


class ExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = run()

    def test_zero_violations_with_coverage(self):
        self.assertEqual(self.r['total_violations'], 0)
        self.assertEqual(self.r['math_status'], 'NO_VIOLATIONS')
        self.assertTrue(self.r['issue_57_status'].startswith('UNRESOLVED'))
        self.assertGreater(self.r['total_cases'], 10000)
        d = self.r['diagnostics']
        for key in ('zero_key', 'alpha_zero', 'erase_at_2alpha_boundary', 'noncontractive_steps',
                    'nonexpansive_steps', 'frobenius_step_tight', 'erase_weakened_small_key',
                    'unit_key_overwrite', 'decoupled_trajectories', 'layout_b_differs_from_shared_padded_key'):
            self.assertGreater(d.get(key, 0), 0, key)
        for key in ('numpy_replay_within_tol', 'tied_equals_transition_core_formula', 'associativity',
                    'geometric_tight', 'linear_growth_exact', 'rejects_nonfinite_or_nonreal'):
            self.assertGreater(self.r['cases'][key], 0, key)

    def test_controls_and_negative_examples(self):
        self.assertTrue(all(v > 0 for v in self.r['negative_controls_violated'].values()))
        for name, row in self.r['negative_examples'].items():
            self.assertTrue(row['exceeds'], name)
        f = self.r['spec_findings']['tied_gate_vs_existing_check_contraction']['counts']
        self.assertGreater(f['tied_rejected_by_check_contraction'], 0)
        self.assertEqual(f['tied_rejections_explained'], f['tied_cases'])

    def test_deterministic(self):
        self.assertEqual(run(), self.r)


if __name__ == '__main__':
    unittest.main()
