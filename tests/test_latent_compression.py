import unittest
from fractions import Fraction as F

import numpy as np

from logistream.core.latent_compression import (
    NUMERICAL, bytes_ratio, cayley_basis, contrast_state_bound, decide, encode, fit_basis,
    is_orthonormal, max_rank, mean, residual_sq, saves, savings_threshold, storage_scalars,
    stored_bytes, stored_error_sq)
from logistream.experiments.latent_compression_experiment import run

SKEW = [[F(0), F(1, 2), F(-2)], [F(-1, 2), F(0), F(3)], [F(2), F(-3), F(0)]]


class StorageTests(unittest.TestCase):
    def test_formula_and_threshold(self):
        self.assertEqual(storage_scalars(8, 4, 2), {'raw': 32, 'basis': 24, 'codes': 8, 'lowrank': 32})
        self.assertFalse(saves(8, 4, 2))                    # equality is not a saving
        self.assertEqual(savings_threshold(8, 4), 2)        # k < 2
        self.assertTrue(saves(8, 4, 1))
        for d in range(1, 40):
            for R in range(1, 12):
                t = savings_threshold(d, R)
                for k in range(d + 1):
                    self.assertEqual(saves(d, R, k), k < t)

    def test_R2_and_full_rank(self):
        for d in range(1, 300):
            self.assertEqual([k for k in range(d + 1) if saves(d, 2, k)], [0])
            self.assertFalse(saves(d, 1, 0))
        for d, R in ((4, 2), (16, 8), (64, 64)):
            self.assertGreaterEqual(bytes_ratio(d, R, d), 1)  # lossless full rank never saves

    def test_bytes_ratio(self):
        self.assertEqual(bytes_ratio(64, 8, 4), F((64 + 256 + 32) * 8, 8 * 64 * 8))
        self.assertEqual(stored_bytes(4, 3, 1, endpoints=2, metadata_bytes=16),
                         {'raw': 96, 'lowrank': (4 + 4 + 3 + 8) * 8 + 16})
        self.assertEqual(max_rank(64, 2), 0)
        self.assertIsNone(max_rank(64, 2, endpoints=2))
        self.assertEqual(max_rank(64, 8), 4)
        self.assertLess(bytes_ratio(64, 8, 4), F(4, 5))
        self.assertGreaterEqual(bytes_ratio(64, 8, 5), F(4, 5))
        self.assertEqual(storage_scalars(8, 4, 2, shared_basis=True)['lowrank'], 8)


class ExactTests(unittest.TestCase):
    def test_cayley_and_decomposition(self):
        cols = cayley_basis(SKEW, 3)
        self.assertTrue(is_orthonormal(cols))
        h = [[F(1), F(2), F(3)], [F(-1), F(0), F(4)], [F(2), F(2), F(-1)]]
        mu = mean(h)
        for k in range(4):
            codes, res = encode(h, mu, cols[:k])
            for x, c, e in zip(h, codes, res):
                z = [a - b for a, b in zip(x, mu)]
                self.assertEqual(sum(a * a for a in z), sum(a * a for a in c) + residual_sq(e))
                for col in cols[:k]:
                    self.assertEqual(sum(a * b for a, b in zip(e, col)), 0)
                if k == 3:
                    self.assertEqual(residual_sq(e), 0)
                if k == 0:
                    self.assertEqual(e, z)

    def test_identical_states_and_nonorthonormal_basis(self):
        h = [[F(1), F(2)]] * 4
        _, res = encode(h, mean(h), [])
        self.assertTrue(all(residual_sq(e) == 0 for e in res))
        # a scaled basis breaks the Pythagoras identity (assumption violated)
        x, mu, u = [F(3), F(4)], [F(0), F(0)], [[F(2), F(0)]]
        c, e = encode([x], mu, u)
        self.assertNotEqual(sum(v * v for v in x), sum(v * v for v in c[0]) + residual_sq(e[0]))

    def test_contrast_bound_from_compressed_endpoints(self):
        er, ej = [F(3, 10), F(-4, 10)], [F(0), F(1, 5)]
        w = F(2)
        actual = sum(v * v for v in [(1 + w) * a - w * b for a, b in zip(er, ej)])
        bound = contrast_state_bound(residual_sq(er), residual_sq(ej), w)
        self.assertEqual(bound, 3 * F(1, 2) + 2 * F(1, 5))
        self.assertLessEqual(actual, bound * bound)
        lone = contrast_state_bound(residual_sq(er), 0, w)
        self.assertGreater(actual, lone * lone)               # omitting w E_j is wrong

    def test_decide(self):
        ok = decide(64, 8, 4, multiple_history_workload=True, contrast_residual_sq=(0, 0), w=1, tau=F(1, 10))
        self.assertTrue(ok.allowed)
        self.assertEqual(ok.reasons, ())
        no = decide(64, 2, 0, multiple_history_workload=False, contrast_residual_sq=(F(1), 0),
                    w=1, tau=F(1, 10), endpoints=2)
        self.assertEqual(set(no.reasons), {'no_multiple_history_workload', 'R_at_most_2', 'no_scalar_savings',
                                           'bytes_ratio_not_below_0.80', 'state_bound_exceeds_tau'})
        edge = decide(64, 8, 4, multiple_history_workload=True, contrast_residual_sq=(F(1, 400), 0),
                      w=1, tau=F(1, 10))
        self.assertTrue(edge.allowed)                         # bound == tau is admitted
        self.assertEqual(edge.state_bound, F(1, 10))


class NumericalTests(unittest.TestCase):
    def test_fit_is_labelled_numerical_and_causal(self):
        rng = np.random.default_rng(0)
        x = rng.standard_normal((6, 2)) @ rng.standard_normal((2, 5))
        h = [[F(float(v)) for v in row] for row in x]
        mu, u, check = fit_basis(h, 2)
        self.assertEqual(check['label'], NUMERICAL)
        self.assertLessEqual(check['orthonormality_defect'], 1e-12)
        self.assertTrue(all(e < F(1, 10 ** 20) for e in stored_error_sq(h, mu, u)))
        h2 = [list(r) for r in h]
        h2[-1] = [v + 100 for v in h2[-1]]
        a, b = fit_basis(h, 1, prefix=3), fit_basis(h2, 1, prefix=3)
        self.assertTrue(np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]))

    def test_input_contract(self):
        bad = [
            lambda: storage_scalars(0, 2, 0), lambda: storage_scalars(4, 2, 5),
            lambda: storage_scalars(4, 2, True), lambda: storage_scalars(4, 2, 1, endpoints=3),
            lambda: savings_threshold(4, 0), lambda: encode([[1, 2], [3]], [0, 0], []),
            lambda: encode([[float('inf'), 1]], [0, 0], []), lambda: encode([[1, 2]], [0, 0], [[1]]),
            lambda: cayley_basis([[0, 1], [1, 0]], 1), lambda: cayley_basis(SKEW, 4),
            lambda: fit_basis([[1, 2]], 3), lambda: fit_basis([[1, 2]], 1, prefix=2),
            lambda: contrast_state_bound(-1, 0, 1),
            lambda: decide(4, 3, 1, multiple_history_workload=True, contrast_residual_sq=(0, 0),
                           w=float('nan'), tau=1),
        ]
        for fn in bad:
            with self.assertRaises(ValueError):
                fn()


class ExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = run()

    def test_zero_violations(self):
        self.assertEqual(self.r['statement_status'], 'NO_VIOLATION')
        self.assertEqual(self.r['total_exact_violations'], 0)
        self.assertEqual(self.r['total_numerical_failures'], 0)
        self.assertGreater(self.r['total_exact_cases'], 10000)
        self.assertTrue(self.r['issue_status'].startswith('NOT_EVALUATED'))

    def test_controls_and_negative_examples(self):
        self.assertTrue(all(v > 0 for v in self.r['negative_controls_violated'].values()))
        for name, row in self.r['negative_examples'].items():
            self.assertTrue(row['exceeds'], name)
        a = self.r['argmax_from_compression']
        self.assertGreater(a['certified'], 0)
        self.assertGreater(a['abstained'], 0)

    def test_byte_table(self):
        t = self.r['byte_table']
        for d in (64, 128, 256):
            self.assertIsNone(t[f'd{d}_R2']['max_k_ratio_lt_0.80_with_2_endpoints_64B_meta'])

    def test_deterministic(self):
        self.assertEqual(run(), self.r)


if __name__ == '__main__':
    unittest.main()
