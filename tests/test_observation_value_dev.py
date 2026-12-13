from fractions import Fraction as F
import unittest

from reproduction.observation_value_dev import compare, report


class ObservationValueDev(unittest.TestCase):
    def test_exact_comparison_and_shift_counterexample(self):
        result = report()
        self.assertEqual(len(result["rows"]), 80)
        for row in result["rows"]:
            self.assertLessEqual(row["cost"], row["budget"])
            self.assertLessEqual(row["error"] + row["abstain"], 1)
            if row["method"] == "value":
                self.assertGreaterEqual(row["net_gain"], 0)
        self.assertEqual(result["flipped_total_at_half"], {"A": F(35, 2), "B": 22})

    def test_hand_examples(self):
        rates = compare(10, 3)
        self.assertEqual(rates["none"].abstain, 1)
        self.assertEqual(rates["fixed"].total, F(9, 2))
        self.assertEqual(rates["random"].total, F(17, 4))
        self.assertEqual(rates["value"].total, 4)
        self.assertEqual(rates["value"].error, F(1, 20))
        self.assertEqual(compare(10, 2)["value"].cost, 1)
        self.assertEqual(compare(1, 3)["value"].cost, 0)
        self.assertEqual(compare(4, 3)["value"].cost, 1)
        self.assertEqual(len(set(compare(10, 0).values())), 1)

    def test_unknown_scope_and_inputs(self):
        for name in ("shift", "dependent", "unknown", None):
            self.assertIsNone(compare(10, 3, model=name))
        for budget in (-1, 4, 1.5, True):
            self.assertIsNone(compare(10, budget))
        for n in (True, 0, 7, 21):
            self.assertIsNone(compare(n, 3))
