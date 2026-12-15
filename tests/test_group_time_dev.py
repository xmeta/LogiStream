from dataclasses import replace
from fractions import Fraction as F
from random import Random
import unittest
from unittest.mock import patch

from reproduction.group_time_dev import COST, Forecast, Scope, forecast, report


class GroupTimeDev(unittest.TestCase):
    def test_exact_reference_and_stale_control(self):
        rows = report()
        self.assertEqual(len(rows), 64)
        for row in rows:
            self.assertTrue(row["lower"] <= row["estimate"] <= row["upper"])
            if row["transition"] == "stable-v1":
                for name in ("lower", "estimate", "upper"):
                    self.assertEqual(row[name], row["initial"][name])
        self.assertEqual(sum(not x["stale_covered"] for x in rows), 16)
        self.assertEqual(sum(x["covered"] for x in rows), 64)

    def test_endpoints_reverse_then_collapse(self):
        args = (Scope("A", "common"), True, "switch-v1", 1)
        start, first, second, last = [forecast(*args, t, COST + 3) for t in range(1, 5)]
        self.assertEqual(first.lower, F(3, 4) * start.lower)
        self.assertEqual(second.lower, 1 - first.upper)
        self.assertEqual(second.upper, 1 - first.lower)
        self.assertIs(type(last), Forecast)
        self.assertEqual((last.lower, last.upper), (F(1, 2), F(1, 2)))
        self.assertEqual(last.initial, start.initial)

    def test_collapsed_forecast_still_requires_the_original_report(self):
        # Fix the transition and horizon before either sign. Tick 4 is a
        # projection of the tick-1 group, not a new observation.
        scope = Scope("A", "common")

        def at_four(sign):
            return forecast(scope, sign, "switch-v1", 1, 4, COST + 3)

        positive, negative = at_four(True), at_four(False)
        for sign, row in ((True, positive), (False, negative)):
            self.assertEqual((row.transition, row.known, row.valid), ("switch-v1", 1, 4))
            self.assertEqual((row.lower, row.estimate, row.upper), (F(1, 2),) * 3)
            self.assertEqual(row.initial.scope, scope)
            self.assertIs(row.initial.positive, sign)
        self.assertLess(negative.initial.upper, positive.initial.lower)
        self.assertEqual(negative.initial.seeds, positive.initial.seeds)

        # A missing sign is not a negative report. Even a constant final
        # step cannot supply the missing tick-1 group.
        with patch("reproduction.source_calibration_dev.Random", wraps=Random) as rng:
            self.assertIsNone(at_four(None))
            rng.assert_not_called()

    def test_unsupported_or_insufficient_before_sampling(self):
        scope = Scope("A", "rare")
        with patch("reproduction.source_calibration_dev.Random") as rng:
            for valid in (0, -1, 5, 2.0, True):
                self.assertIsNone(forecast(scope, True, "stable-v1", 1, valid, COST+5))
            for known in (0, 2, True):
                self.assertIsNone(forecast(scope, True, "stable-v1", known, 3, COST+2))
            for changed in (replace(scope, tick=2), replace(scope, iid=None),
                            replace(scope, model="unknown"), replace(scope, domain="other")):
                self.assertIsNone(forecast(changed, True, "switch-v1", 1, 2, COST+1))
            self.assertIsNone(forecast(scope, True, "unknown", 1, 2, COST+1))
            self.assertIsNone(forecast(scope, True, "stable-v1", 1, 3, COST+1))
            rng.assert_not_called()
