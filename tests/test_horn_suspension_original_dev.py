import unittest
from unittest.mock import patch

from reproduction import horn_budget_solver as solver
from reproduction import horn_suspension_original_dev as dev
from reproduction.horn_original_check import check_original


class SuspensionOriginalTests(unittest.TestCase):
    # A <- B, B <- A, B <- C. The empty body for unrelated U stays in
    # the original input (and is scanned when checking a negative cut).
    rules = ((0, (1,)), (1, (0,)), (1, (2,)), (9, ()))

    def test_support_added_then_withdrawn(self):
        for facts, positive, candidate, status in (
            ((), False, {0, 1, 2}, "NONDERIVED"),
            ((2,), True, [2, 0], "VERIFIED"),
            ((), False, {0, 1, 2}, "NONDERIVED"),
        ):
            q = solver.Query(frozenset(facts), self.rules, 0)
            with self.subTest(facts=facts), patch.object(
                dev, "check_original", wraps=check_original,
            ) as checker:
                self.assertEqual(dev.run_suspended_original(q, 40)[0], status)
                checker.assert_called_once()
                checked, sign, evidence, _ = checker.call_args.args
                self.assertIs(checked, q)
                self.assertIs(sign, positive)
                self.assertEqual(evidence, candidate)

    def test_checker_only_gets_unused_budget(self):
        # Index: 4 heads + 3 premises. Search: 12 ticks with C, 13 without.
        # Original check: 1 + 2 proof IDs + 2 premises, or
        # 1 + 3 cut members + 4 original heads + 3 premises.
        for facts, spent, needed, status in (
            ((2,), 7 + 12, 5, "VERIFIED"),
            ((), 7 + 13, 11, "NONDERIVED"),
        ):
            q = solver.Query(frozenset(facts), self.rules, 0)
            with self.subTest(facts=facts), patch.object(
                dev, "check_original", wraps=check_original,
            ) as checker:
                for cap in (0, spent - 1):
                    self.assertEqual(dev.run_suspended_original(q, cap), ("UNKNOWN", cap))
                checker.assert_not_called()
                for cap in (spent, spent + needed - 1):
                    self.assertEqual(dev.run_suspended_original(q, cap), ("UNKNOWN", cap))
                cap = spent + needed
                self.assertEqual(dev.run_suspended_original(q, cap), (status, cap))
                self.assertEqual([c.args[-1] for c in checker.call_args_list], [0, needed - 1, needed])

    def test_cycle_only_candidate_rejected_if_search_lost_producer(self):
        q = solver.Query(frozenset({2}), self.rules, 0)

        def incomplete_index(query, meter):
            producers, consumers, empty = solver.make_index(query, meter)
            producers[1].remove(2)  # Omit B <- C from the search view only.
            return producers, consumers, empty

        with patch.object(dev, "make_index", side_effect=incomplete_index), patch.object(
            dev, "check_original", wraps=check_original,
        ) as checker:
            self.assertEqual(dev.run_suspended_original(q, 40)[0], "INVALID")
            checker.assert_called_once()
            original, positive, cut, _ = checker.call_args.args
            self.assertIs(original, q)
            self.assertIs(positive, False)
            self.assertEqual(cut, {0, 1})

    def test_invalid_budget_does_not_start_search(self):
        q = solver.Query(frozenset(), self.rules, 0)
        with patch.object(dev, "make_index") as search:
            for cap in (-1, True, 1.0):
                with self.subTest(cap=cap), self.assertRaises(ValueError):
                    dev.run_suspended_original(q, cap)
            search.assert_not_called()
