"""Stop-rule and cost tests for #56 (docs/phase6-stage-c.md section 7). NumPy only."""
import math
import unittest

import numpy as np

from logistream.core import adaptive_depth as AD


def seq(hs, ls):
    return list(zip(hs, ls))


class Recorder:
    """Yields loops lazily and records how many were requested."""
    def __init__(self, hs, ls):
        self.items, self.taken = seq(hs, ls), 0

    def __iter__(self):
        for x in self.items:
            self.taken += 1
            yield x


H = np.ones((3, 4))
L = np.array([0.0, 1.0, 2.0])


class TestStopRule(unittest.TestCase):
    def test_immediate_convergence_stops_at_two(self):
        rec = Recorder([H] * 16, [L] * 16)
        r, l, trace = AD.adaptive(rec, 0.0, 0.0)
        self.assertEqual((r, rec.taken, len(trace)), (2, 2, 1))
        self.assertEqual(trace[0], (0.0, 0.0))

    def test_oscillation_runs_to_cap(self):
        hs = [H if k % 2 else -H for k in range(16)]
        ls = [L if k % 2 else L[::-1] for k in range(16)]
        r, l, trace = AD.adaptive(seq(hs, ls), 0.5, 0.5)
        self.assertEqual((r, len(trace)), (16, 15))
        np.testing.assert_array_equal(l, ls[15])

    def test_both_thresholds_required(self):
        # delta 0 while change large, and the reverse: neither may stop.
        r, _, _ = AD.adaptive(seq([H] * 16, [L if k % 2 else L[::-1] for k in range(16)]), 0.1, 0.1)
        self.assertEqual(r, 16)
        r, _, _ = AD.adaptive(seq([H * (k + 1) if k % 2 else -H for k in range(16)], [L] * 16), 0.1, 0.1)
        self.assertEqual(r, 16)

    def test_nonfinite_is_not_converged_even_with_infinite_thresholds(self):
        bad = np.full((3, 4), np.nan)
        hs = [H, bad, bad] + [H] * 13
        r, _, trace = AD.adaptive(seq(hs, [L] * 16), math.inf, math.inf)
        self.assertEqual(r, 5)  # r = 2, 3, 4 each touch a NaN state; r = 5 compares H with H
        self.assertTrue(all(math.isinf(d) for d, _ in trace[:3]))

    def test_nonfinite_logits(self):
        ls = [L, np.array([np.inf, 0.0, 0.0])] + [L] * 14
        r, _, trace = AD.adaptive(seq([H] * 16, ls), math.inf, math.inf)
        self.assertTrue(math.isinf(trace[0][1]))
        self.assertEqual(r, 4)  # loops 2 and 3 both involve the nonfinite logits

    def test_single_rule_tv_is_zero(self):
        self.assertEqual(AD.change([3.0], [-7.0]), 0.0)

    def test_threshold_extremes(self):
        hs = [H * (1 + 0.1 * k) for k in range(16)]
        ls = [L * (1 + 0.1 * k) for k in range(16)]
        r, l, _ = AD.adaptive(seq(hs, ls), -1.0, -1.0)
        self.assertEqual(r, 16)
        np.testing.assert_array_equal(l, ls[15])
        r, l, _ = AD.adaptive(seq(hs, ls), math.inf, math.inf)
        self.assertEqual(r, 2)
        np.testing.assert_array_equal(l, ls[1])

    def test_delta_definition(self):
        a, b = np.zeros((2, 2)), np.full((2, 2), 2.0)
        self.assertAlmostEqual(AD.delta(a, b), 4.0 / (4.0 + 1e-12))
        self.assertEqual(AD.delta(b, b), 0.0)
        with self.assertRaises(ValueError):
            AD.delta(a, np.zeros(3))

    def test_bad_inputs(self):
        for t in (float('nan'), True, '0.1', None):
            with self.assertRaises(ValueError):
                AD.adaptive(seq([H] * 16, [L] * 16), t, 0.1)
        with self.assertRaises(ValueError):
            AD.change([], [])
        with self.assertRaises(ValueError):
            AD.change([1.0, 2.0], [1.0])


class TestTraceEquivalence(unittest.TestCase):
    def test_stop_from_trace_matches_lazy_rule(self):
        rng = np.random.default_rng(56)
        for _ in range(200):
            scale = rng.choice([0.0, 1e-3, 1e-1, 1.0])
            hs = [np.ones((4, 3)) + scale * rng.standard_normal((4, 3)) for _ in range(16)]
            ls = [rng.standard_normal(5) * rng.choice([0.0, 0.01, 1.0]) for _ in range(16)]
            if rng.random() < 0.1:
                hs[int(rng.integers(16))] = np.full((4, 3), np.nan)
            for td, tc in ((0.003, 0.01), (0.1, 0.1), (0.3, 0.3), (-1, -1), (math.inf, math.inf)):
                r, _, trace = AD.adaptive(seq(hs, ls), td, tc)
                full = [(AD.delta(hs[k - 1], hs[k]), AD.change(ls[k - 1], ls[k])) for k in range(1, 16)]
                self.assertEqual(trace, full[:len(trace)])
                self.assertEqual(AD.stop_from_trace(full, td, tc), r)

    def test_trace_length(self):
        with self.assertRaises(ValueError):
            AD.stop_from_trace([(0.0, 0.0)], 0.1, 0.1)


class TestCost(unittest.TestCase):
    def test_hand_sized(self):
        a, n, f = 3, 2, 5
        self.assertEqual(AD.cost_fixed(a, n, f), 320 * 3 + 16 * 8192 * 5 + 64 * 2 + 5)
        self.assertEqual(AD.cost_adaptive(a, n, 4, f),
                         320 * 3 + 4 * 8192 * 5 + 4 * 64 * 2 + 3 * (96 * 3 + 3 * 2) + 5)
        self.assertEqual(AD.cost_deepening(a, n, 8, 4, f), 320 * 3 + 8 * 8192 * 5 + 4 * 64 * 2 + 5)

    def test_adaptive_at_full_depth_costs_more_than_fixed(self):
        a, n = 120, 120
        ratio = AD.cost_adaptive(a, n, 16, 0) / AD.cost_fixed(a, n, 0)
        self.assertGreater(ratio, 1.0)
        self.assertLess(ratio, 1.01)

    def test_weights_match_model(self):
        self.assertEqual((AD.W_LOOP, AD.W_HEAD, AD.W_EMBED, AD.W_CHECK_ATOM), (8192, 64, 320, 96))

    def test_validation(self):
        for args in ((-1, 1, 0), (1, 1, True), (1.0, 1, 0)):
            with self.assertRaises(ValueError):
                AD.cost_fixed(*args)
        with self.assertRaises(ValueError):
            AD.cost_adaptive(1, 1, 17, 0)
        with self.assertRaises(ValueError):
            AD.cost_deepening(1, 1, 4, 5, 0)


if __name__ == '__main__':
    unittest.main()
