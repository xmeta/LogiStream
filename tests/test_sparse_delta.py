import unittest
from fractions import Fraction as F

from logistream.core.certified_guidance import CERTIFIED, HEURISTIC
from logistream.core.sparse_delta import (
    REFRESH, REPLAY, REUSE, Context, DeltaProjection, NormBounds, fixed_mask, gram, is_psd, matvec,
    refresh_rule, sparse_update, spectral_sq_upper, sqnorm, threshold_mask, topk_mask)
from logistream.experiments.sparse_delta_experiment import run

W = [[F(1), F(2), F(0)], [F(0), F(-1), F(3)]]
B = [F(1, 2), F(-1)]


def affine(x):
    return [a + b for a, b in zip(matvec(W, x), B)]


class UpdateTests(unittest.TestCase):
    def test_identity_and_cached_effective_delta(self):
        c, x = [F(1), F(0), F(2)], [F(2), F(1, 10), F(-1)]
        c_new, y_new, r, counts = sparse_update(W, c, affine(c), x, threshold_mask(
            [a - b for a, b in zip(x, c)], F(1, 2)))
        self.assertEqual(r, [F(0), F(1, 10), F(0)])
        self.assertEqual(c_new, [F(2), F(0), F(-1)])
        err = [a - b for a, b in zip(affine(x), y_new)]
        self.assertEqual(err, matvec(W, r))                     # W x + b - y_new = W (I-M) d
        self.assertEqual((counts['selected'], counts['mac'], counts['cache_writes']), (2, 4, 4))

    def test_all_channels_and_no_channels(self):
        c, x = [F(1), F(0), F(2)], [F(3), F(-1), F(5)]
        d = [a - b for a, b in zip(x, c)]
        _, y_all, _, _ = sparse_update(W, c, affine(c), x, threshold_mask(d, 0))
        self.assertEqual(y_all, affine(x))
        c0, y0, r0, counts = sparse_update(W, c, affine(c), x, topk_mask(d, 0))
        self.assertEqual((c0, y0, r0, counts['mac']), (c, affine(c), d, 0))

    def test_mask_rules(self):
        self.assertEqual(topk_mask([F(1), F(-3), F(3)], 1), (False, True, False))  # tie: lowest index
        self.assertEqual(threshold_mask([F(1, 2), F(2, 3)], F(1, 2)), (False, True))  # strict
        self.assertEqual(fixed_mask(3, (1,)), (False, True, False))

    def test_norm_bounds_are_certified_upper_bounds(self):
        s2, how = spectral_sq_upper([[F(3), F(0)], [F(0), F(1, 2)]])
        self.assertEqual((s2, how), (F(9), 'psd_certified'))  # tight for a diagonal W
        s2, how = spectral_sq_upper(W)
        g = gram(W)
        self.assertEqual(g, [[5, -2], [-2, 10]])
        self.assertTrue(is_psd([[(s2 if i == j else 0) - g[i][j] for j in range(2)] for i in range(2)]))
        self.assertLessEqual(s2, sum(sqnorm(r) for r in W))
        nb = NormBounds.of(W)
        r = [F(1), F(-1), F(1, 3)]
        actual = sqnorm(matvec(W, r))
        for method in ('spectral', 'frobenius', 'columns', 'best'):
            ub = nb.residual(r, method)
            self.assertLessEqual(actual, ub * ub, method)
        self.assertEqual(nb.residual(r), min(nb.residual(r, m) for m in ('spectral', 'frobenius', 'columns')))

    def test_psd(self):
        self.assertTrue(is_psd([[F(1), F(1)], [F(1), F(1)]]))
        self.assertFalse(is_psd([[F(0), F(1)], [F(1), F(0)]]))
        self.assertFalse(is_psd([[F(-1, 10 ** 30)]]))
        with self.assertRaises(ValueError):
            is_psd([[F(1), F(2)], [F(0), F(1)]])


class RuleTests(unittest.TestCase):
    def test_refresh_rule_is_conservative(self):
        self.assertEqual(refresh_rule(F(1, 10), 2, F(1, 10), F(1, 2)), (REUSE, F(3, 10)))
        self.assertEqual(refresh_rule(F(1, 10), 2, F(1), F(1, 2)), (REFRESH, F(1, 5)))  # not 0
        self.assertEqual(refresh_rule(F(1, 10), 2, None, F(1, 2)), (REFRESH, F(1, 5)))  # unavailable
        self.assertEqual(refresh_rule(F(1), 2, 0, F(1, 2)), (REPLAY, F(0)))
        self.assertEqual(refresh_rule(0, 2, F(1, 2), F(1, 2)), (REUSE, F(1, 2)))       # boundary

    def test_invalidation_on_any_context_change(self):
        base = Context.make(W, B, request=1)
        for ctx in (Context.make(W, [F(0), F(0)], request=1), Context.make(W, B, request=2),
                    Context.make(W, B, request=1, dtype='float32'), Context.make(W, B, request=1, snapshot=9),
                    Context.make(W, B, request=1, basis='rotated')):
            p = DeltaProjection()
            p.project([1, 2, 3], base, lambda d: topk_mask(d, 0))
            y, eta, mode = p.project([2, 2, 3], ctx, lambda d: topk_mask(d, 0))
            self.assertEqual((mode, eta, p.counts['invalidations']), ('dense', 0, 1))
            self.assertEqual(y, [a + b for a, b in zip(matvec(ctx.weights, [2, 2, 3]), ctx.bias)])
        p = DeltaProjection()
        p.project([1, 2, 3], base, lambda d: topk_mask(d, 0))
        y, eta, mode = p.project([2, 2, 3], base, lambda d: topk_mask(d, 0))
        self.assertEqual(mode, 'sparse')
        self.assertGreater(eta, 0)
        self.assertLessEqual(sqnorm([a - b for a, b in zip(affine([2, 2, 3]), y)]), eta * eta)

    def test_stale_cache_violates_bound(self):
        w2 = [[F(1), F(2), F(1)], [F(0), F(-1), F(3)]]
        c, x = [F(1), F(1), F(1)], [F(1), F(1), F(2)]
        _, y_new, r, _ = sparse_update(w2, c, affine(c), x, (True, True, True))
        self.assertEqual(sqnorm(r), 0)       # the bound claims exactness ...
        self.assertNotEqual([a + b for a, b in zip(matvec(w2, x), B)], y_new)  # ... but y is stale

    def test_input_contract(self):
        bad = [
            lambda: sparse_update(W, [0, 0, 0], [0, 0], [float('nan'), 0, 0], (True,) * 3),
            lambda: sparse_update(W, [0, 0, 0], [0, 0], [float('inf'), 0, 0], (True,) * 3),
            lambda: sparse_update(W, [0, 0, 0], [0, 0], [0, 0, 0], (1, 0, 0)),
            lambda: sparse_update(W, [0, 0, 0], [0, 0], [0, 0, 0], (True,)),
            lambda: sparse_update(W, [0, 0], [0, 0], [0, 0, 0], (True,) * 3),
            lambda: sparse_update([[1], [1, 2]], [0], [0, 0], [0], (True,)),
            lambda: topk_mask([1, 2], -1), lambda: topk_mask([1, 2], 1.0),
            lambda: threshold_mask([1], -F(1, 10 ** 40)), lambda: threshold_mask({1: 2}, 0),
            lambda: fixed_mask(2, (True,)), lambda: refresh_rule(-1, 1, 0, 1),
            lambda: refresh_rule(0, 1, -1, 1), lambda: Context.make(W, [0, 0, 0]),
            lambda: DeltaProjection().project([1, 2], Context.make(W, B), None),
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
        self.assertEqual(self.r['total_violations'], 0)
        self.assertGreater(self.r['total_cases'], 5000)

    def test_controls_and_coverage(self):
        self.assertTrue(all(v > 0 for v in self.r['negative_controls_violated'].values()))
        for key in ('last_actual_delta', 'refresh_resets_trajectory_error', 'omit_lipschitz_of_W',
                    'stale_cache_after_weight_change', 'spectral_rounded_down'):
            self.assertIn(key, self.r['negative_controls_violated'])
        d = self.r['diagnostics']
        for key in ('spectral_tight', 'spectral_psd_certified', 'noncontractive_trajectories',
                    'nonzero_error_after_refresh', 'refresh_with_carried_error'):
            self.assertGreater(d.get(key, 0), 0, key)
        drift = {k: F(v) for k, v in self.r['drift_stream_final_error_sq'].items()}
        self.assertGreater(drift['last_actual_final_max'], 100 * drift['cached_final_max'])

    def test_negative_examples(self):
        for name, row in self.r['negative_examples'].items():
            self.assertTrue(row['exceeds'], name)
        self.assertEqual(self.r['negative_examples']['nonlinear_upstream_delta']['status'], HEURISTIC)
        self.assertEqual(self.r['negative_examples']['noncontractive_growth']['status'], CERTIFIED)

    def test_policy_counts(self):
        p = self.r['policy_counts']
        steps = {row['steps'] for row in p.values()}
        self.assertEqual(len(steps), 1)
        self.assertEqual(p['dense']['dense_refresh'], p['dense']['steps'])
        self.assertEqual(p['threshold_0'].get('replay', 0), 0)
        self.assertEqual(p['topk_none'].get('selected', 0), 0)
        self.assertLess(p['threshold_0']['mac'], p['dense']['mac'])

    def test_deterministic(self):
        self.assertEqual(run(), self.r)


if __name__ == '__main__':
    unittest.main()
