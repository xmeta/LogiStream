from dataclasses import replace
from fractions import Fraction as F
import math
import unittest
from unittest.mock import patch

from reproduction.source_calibration_dev import COST, GroupRate, Scope, estimate, report


class SourceCalibrationDev(unittest.TestCase):
    def test_fixed_cells_and_separate_samples(self):
        cells = report()["cells"]
        seeds = [s for cell in cells for s in (*cell["seeds"], cell["dev_seed"])]
        self.assertEqual(len(set(seeds)), 16)
        for cell, expected in zip(cells, (F(1, 2), F(9, 10), F(16, 25), F(5, 6))):
            self.assertEqual(cell["groups"][1]["exact"], expected)
            self.assertEqual(cell["unknown"], ["time", "dependence", "budget"])
            self.assertTrue(0 <= cell["brier"] <= 1 and math.isfinite(cell["nll"]))
            for row in cell["groups"]:
                lo, hi = row["bounds"]
                self.assertTrue(0 <= lo <= row["estimate"] <= hi <= 1)
                self.assertEqual(row["covered"], lo <= row["exact"] <= hi)
        self.assertEqual([c["population_accuracy"] for c in cells[:2]], [F(9, 10)] * 2)
        # Same distribution of reports, reversed labels: an old interval can miss.
        drift = cells[1]["groups"][1]
        self.assertEqual(drift["flipped_exact"], F(1, 10))
        self.assertLess(drift["flipped_exact"], drift["bounds"][0])

    def test_unknown_before_reading_any_trials(self):
        scope = Scope("A", "rare")
        with patch("reproduction.source_calibration_dev.Random") as rng:
            for unknown in (replace(scope, model="dev-v2"), replace(scope, tick=2),
                            replace(scope, source="other"), replace(scope, domain="other"),
                            replace(scope, iid=None), replace(scope, iid=False)):
                self.assertIsNone(estimate(unknown, True, COST))
            for budget in (COST - 1, -1, True, float("inf")):
                self.assertIsNone(estimate(scope, True, budget))
            self.assertIsNone(estimate(scope, 0.97, COST))
            rng.assert_not_called()

    def test_unit_upper_endpoint_remains_group_statistic_only(self):
        rate = estimate(Scope("B", "rare"), True, COST)
        self.assertIs(type(rate), GroupRate)
        self.assertEqual(rate.upper, F(1))
        self.assertLess(rate.lower, rate.upper)
        self.assertFalse(hasattr(rate, "proposition"))
        self.assertFalse(hasattr(rate, "certificate"))
