"""Synthetic float64 boundary coverage for the adaptive stop rule."""
import math
import unittest

import numpy as np

from logistream.core import adaptive_depth as AD


class AdaptiveOverflowTests(unittest.TestCase):
    def test_overflowed_state_norm_is_not_zero_change(self):
        cur = np.array([[1e160, 1e160]], dtype=np.float64)
        prev = cur + 1e145
        independent = math.hypot(*(cur - prev).flat) / math.hypot(*cur.flat)
        self.assertGreater(independent, 0)
        self.assertTrue(math.isinf(AD.delta(prev, cur)))
        logits = np.zeros(1)
        depth, _, trace = AD.adaptive([(prev, logits), (cur, logits), (cur, logits)],
                                      0.0, 0.0, cap=3)
        self.assertEqual(depth, 3)
        self.assertEqual(trace[0], (math.inf, 0.0))
