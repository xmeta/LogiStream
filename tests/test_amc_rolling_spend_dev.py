"""Synthetic charge ageing at the existing dispatch boundary."""
import unittest

from logistream.core.amc import Budget, INT_MAX, Usage
from reproduction.amc_rolling_spend_dev import rolling_spent
from reproduction.amc_schedule_dev import _preflight


class RollingSpendTests(unittest.TestCase):
    def test_lower_edge_expiry_removes_only_the_budget_reason(self):
        charges = ((7, Usage(9, 9, 9)), (8, Usage(1, 2, 1)),
                   (10, Usage(1, 2, 1)), (10, Usage(1, 1, 0)))
        cap = Budget(3, 4, 2)
        extra = Usage(1, 1, 1)
        expected = ("fixture-old-tip", 2)
        moved = ("fixture-new-tip", 3)
        for now, total, budget_reasons in (
            (10, Usage(3, 5, 2), {"budget"}),
            (11, Usage(2, 3, 1), set()),
        ):
            for observed, source_reasons in ((expected, set()), (moved, {"source moved"})):
                with self.subTest(now=now, observed=observed):
                    spent = rolling_spent(charges, now=now, window=3)
                    self.assertEqual(spent, total)
                    self.assertEqual(_preflight(
                        now=now, deadline=12, expected_raw=expected, observed_raw=observed,
                        spent=spent, extra=extra, budget=cap,
                    ), budget_reasons | source_reasons)

    def test_invalid_ticks_or_usage_are_not_dropped(self):
        good = ((10, Usage(1, 1, 1)),)
        for row in ((12, Usage(1, 1, 1)), (True, Usage(1, 1, 1)), (7, (1, 1, 1))):
            with self.subTest(row=row), self.assertRaises(ValueError):
                rolling_spent(good + (row,), now=11, window=3)

    def test_maximum_usage_is_exact_and_overflow_is_rejected(self):
        max_charge = ((10, Usage(INT_MAX, 0, 0)),)
        spent = rolling_spent(max_charge, now=11, window=3)
        self.assertEqual(spent, Usage(INT_MAX, 0, 0))
        self.assertTrue(Budget(INT_MAX, 1, 1).admits(spent))
        with self.assertRaises(ValueError):
            rolling_spent(max_charge + ((11, Usage(1, 0, 0)),), now=11, window=3)
