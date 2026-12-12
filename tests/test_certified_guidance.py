import unittest
from fractions import Fraction as F

import numpy as np

from logistream.core.certified_guidance import (
    CERTIFIED, HEURISTIC, Step, certified_argmax, contrast, contrast_bound,
    head_logit_bound, linf, propagate, q, same_candidates, sqrt_upper, w_cap)
from logistream.experiments.certified_guidance_experiment import run


class BoundTests(unittest.TestCase):
    def test_contrast_bound_formula_and_tightness(self):
        self.assertEqual(contrast_bound(F(1, 3), F(1, 5), 2), 3 * F(1, 3) + 2 * F(1, 5))
        self.assertEqual(contrast_bound(1, 1, F(-1, 2)), F(1, 2) + F(1, 2))
        # d_j = -d_r attains the bound exactly for w >= 0
        hr, hj, d, w = [F(1), F(2)], [F(-1), F(3)], [F(1, 10), F(-1, 20)], F(3)
        actual = linf(contrast([a + b for a, b in zip(hr, d)], [a - b for a, b in zip(hj, d)], w),
                      contrast(hr, hj, w))
        self.assertEqual(actual, contrast_bound(F(1, 10), F(1, 10), w))

    def test_w_cap_boundaries(self):
        self.assertEqual(w_cap(1, 2, 1, 5), 0)            # E_R = tau
        self.assertIsNone(w_cap(F(3, 2), 1, 1, 5))        # E_R > tau
        self.assertEqual(w_cap(0, 0, 1, 5), 5)            # both zero: policy cap only
        self.assertEqual(w_cap(0, 0, 0, 5), 5)
        self.assertEqual(w_cap(F(1, 2), F(1, 2), 1, 10 ** 9), F(1, 2))
        self.assertEqual(w_cap(F(1, 10 ** 30), 0, 1, 10 ** 9), 10 ** 9)
        w = w_cap(F(1, 7), F(2, 9), F(1, 2), 100)
        self.assertEqual(contrast_bound(F(1, 7), F(2, 9), w), F(1, 2))

    def test_propagation_status(self):
        status, b = propagate(F(1, 10), [Step(2, (F(1, 100), F(1, 50)), True), Step(F(1, 2), (), True)])
        self.assertEqual(status, CERTIFIED)
        self.assertEqual(b, [F(1, 5) + F(3, 100), (F(1, 5) + F(3, 100)) / 2])
        self.assertEqual(propagate(0, [Step(1, (), False)])[0], HEURISTIC)
        self.assertEqual(propagate(0, [Step(1, (), True, route_switch=True)])[0], HEURISTIC)
        with self.assertRaises(ValueError):
            propagate(0, [(1, ())])

    def test_sqrt_and_head(self):
        self.assertEqual(sqrt_upper(F(49, 4)), F(7, 2))
        u = sqrt_upper(2)
        self.assertTrue(u * u >= 2 and (u - F(1, 10 ** 40)) ** 2 < 2)
        self.assertEqual(head_logit_bound([[3, 4], [1, 0]], F(1, 2), F(1, 100)), F(5, 2) + F(1, 100))

    def test_argmax_strict_margin(self):
        self.assertEqual(certified_argmax([F(3), F(1)], F(1, 2)), 0)
        self.assertIsNone(certified_argmax([F(3), F(2)], F(1, 2)))   # margin == 2 eps
        self.assertIsNone(certified_argmax([F(1), F(1)], 0))         # exact tie
        self.assertEqual(certified_argmax([F(1)], 10 ** 9), 0)

    def test_input_contract(self):
        for bad in (float('nan'), float('inf'), True, '1', None, complex(1, 0)):
            with self.assertRaises(ValueError):
                q(bad)
        self.assertEqual(q(0.1), F(0.1))                   # exact binary value
        self.assertNotEqual(q(0.1), F(1, 10))
        self.assertEqual(q(np.float32(0.5)), F(1, 2))
        with self.assertRaises(ValueError):
            contrast_bound(-1, 0, 1)
        with self.assertRaises(ValueError):
            contrast([1, 2], [1], 1)                       # changed candidate set
        with self.assertRaises(ValueError):
            certified_argmax([], 0)
        for bad in ({1, 2}, {0: 1}, 'ab', 3):
            with self.assertRaises(ValueError):
                certified_argmax(bad, 0)
        with self.assertRaises(ValueError):
            sqrt_upper(2, digits=-1)
        with self.assertRaises(ValueError):
            propagate(0, [Step(1, F(1, 2), True)])

    def test_candidate_identity(self):
        self.assertEqual(same_candidates(['a', 'b'], ('a', 'b')), ('a', 'b'))
        for a, b in ((('a', 'b'), ('b', 'a')), (('a', 'b'), ('a', 'c')), (('a', 'a'), ('a', 'a')),
                     ({'a', 'b'}, ('a', 'b'))):
            with self.assertRaises(ValueError):
                same_candidates(a, b)


class ExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = run()

    def test_zero_violations(self):
        self.assertEqual(self.r['status'], 'SUPPORTED')
        self.assertEqual(self.r['total_violations'], 0)
        self.assertGreater(self.r['total_cases'], 1000)

    def test_controls_and_coverage(self):
        self.assertTrue(all(v > 0 for v in self.r['negative_controls_violated'].values()))
        d = self.r['diagnostics']
        for key in ('contrast_tight', 'contrast_cancellation_slack', 'noncontractive_steps',
                    'w_cap_none', 'argmax_near_tie', 'argmax_abstained', 'argmax_certified'):
            self.assertGreater(d.get(key, 0), 0, key)

    def test_negative_examples_are_not_certified(self):
        neg = dict(self.r['negative_examples'])
        for key in ('changed_length_rejected', 'unordered_container_rejected'):
            self.assertTrue(neg.pop(key))
        self.assertTrue(neg['reorder_without_ids']['ids_check_rejects'])
        for name, row in neg.items():
            self.assertTrue(row['exceeds'], name)
            if 'status' in row:
                self.assertEqual(row['status'], HEURISTIC, name)

    def test_capped_policy_stays_within_tau(self):
        p = self.r['policy_toy']
        self.assertEqual(p['capped_w']['within_tau'], p['capped_w']['requests'])
        self.assertGreater(p['capped_w']['dense_recomputes'], 0)
        self.assertLess(p['fixed_w']['within_tau'], p['fixed_w']['requests'])
        self.assertEqual(p['adaptive_w']['within_tau'], p['adaptive_w']['requests'])
        self.assertLess(p['margin_w']['within_tau'], p['margin_w']['requests'])

    def test_deterministic(self):
        self.assertEqual(run(), self.r)


if __name__ == '__main__':
    unittest.main()
