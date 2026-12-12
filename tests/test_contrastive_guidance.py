import math
import random
import unittest

from logistream.core.contrastive_guidance import check_depths, contrast, margin, w_margin
from logistream.core.guided_search import search
from logistream.core.semantic_core import Snapshot

A, B, C, Q = (('likes', 'a', x) for x in 'bcdq')


class TestContrast(unittest.TestCase):
    def test_zero_weight_is_base(self):
        late = [0.3, -1.0, 2.0]
        self.assertEqual(contrast(late, [9.0, 9.0, 9.0], 0), late)
        self.assertEqual(contrast(late, None, 0.0), late)  # early unused at w=0

    def test_formula_and_alignment(self):
        self.assertEqual(contrast([1.0, 2.0], [0.0, 3.0], 0.5), [1.5, 1.5])
        with self.assertRaises(ValueError):
            contrast([1.0, 2.0], [1.0], 1.0)  # candidate sets must align

    def test_rejects_bad_input(self):
        for w in (-0.5, math.nan, math.inf, True, '1'):
            with self.assertRaises(ValueError):
                contrast([1.0], [0.0], w)
        for v in ([], [math.nan], [True], 'ab', None):
            with self.assertRaises(ValueError):
                contrast(v, [0.0], 1.0)
        with self.assertRaises(ValueError):
            contrast([1e308], [-1e308], 2.0)  # overflow is not silently inf
        for args in ((4, 4), (4, 0), (1, 1), (4.0, 1), (4, True)):
            with self.assertRaises(ValueError):
                check_depths(*args)
        check_depths(4, 1)

    def test_margin_weight(self):
        self.assertEqual(margin([3.0]), math.inf)
        self.assertEqual(w_margin([3.0], 2.0, 1.0), 0.0)
        self.assertEqual(w_margin([1.0, 1.0], 2.0, 1.0), 2.0)   # tie: full contrast
        self.assertEqual(w_margin([3.0, 1.0], 2.0, 1.0), 0.0)   # decided: none
        self.assertAlmostEqual(w_margin([1.5, 1.0], 2.0, 1.0), 1.0)
        for bad in ((-1, 1), (1, 0), (1, math.nan)):
            with self.assertRaises(ValueError):
                w_margin([1.0, 0.0], *bad)

    def test_affine_head_hidden_equals_logit_contrast(self):
        rng = random.Random(0)
        for _ in range(200):
            d, w = rng.randint(1, 6), rng.choice([0.25, 0.5, 1, 2])
            a = [rng.uniform(-2, 2) for _ in range(d)]
            bias = rng.uniform(-1, 1)
            head = lambda h: sum(x * y for x, y in zip(a, h)) + bias
            hR = [rng.uniform(-3, 3) for _ in range(d)]
            hj = [rng.uniform(-3, 3) for _ in range(d)]
            hidden = head([x + w * (x - y) for x, y in zip(hR, hj)])
            logit = contrast([head(hR)], [head(hj)], w)[0]
            self.assertAlmostEqual(hidden, logit, places=9)

    def test_can_help_and_can_hurt(self):
        # Rule 0 is the only proof step; 1 and 2 are distractors.
        snap = Snapshot(0, frozenset({A}), ((Q, (A,)), (B, (A,)), (C, (A,))))
        run = lambda s: search(snap, Q, lambda st, ids: [s[k] for k in ids], budget=1).status
        # Early correct, late wrong: late prefers 1 slightly, early strongly preferred 0.
        late, early = [1.0, 1.1, 0.0], [3.0, 0.0, 0.0]
        self.assertEqual(run(late), 'UNKNOWN')
        self.assertEqual(run(contrast(late, early, 1.0)), 'UNKNOWN')  # extrapolates away
        # Late improving toward 0: contrast amplifies the trend and helps.
        late, early = [1.0, 1.1, 0.0], [0.0, 1.2, 0.0]
        self.assertEqual(run(contrast(late, early, 1.0)), 'VERIFIED')
        # Reinforcing a wrong hypothesis: late already wrong and moving further away.
        late, early = [1.0, 1.2, 0.0], [1.0, 0.5, 0.0]
        self.assertEqual(run(contrast(late, early, 1.0)), 'UNKNOWN')
        # Identical states: contrast is a no-op.
        self.assertEqual(contrast(late, late, 2.0), late)


if __name__ == '__main__':
    unittest.main()
