import unittest
from unittest.mock import patch

from reproduction import horn_indexed_original_dev as dev
from reproduction.horn_budget_solver import Query
from reproduction.horn_original_check import check_original
from reproduction.horn_suspension_original_dev import run_suspended_original


class CommonOriginalArmTests(unittest.TestCase):
    rules = ((0, (1,)), (1, (0,)), (1, (2,)), (9, ()))
    modes = ("whole", "cone", "suspended")

    def test_common_caps_preserve_valid_evidence_and_expose_paired_reversal(self):
        for facts, status, cut, caps in (
                ({2}, "VERIFIED", (2, 0), (28, 36, 26)),
                (set(), "NONDERIVED", frozenset({0, 1, 2}), (32, 40, 34))):
            q = Query(frozenset(facts), self.rules, 0)
            with self.subTest(facts=facts), patch.object(
                dev, "check_original", wraps=check_original,
            ) as checker:
                for mode, cap in zip(self.modes, caps):
                    result = dev.run_horn_original_arm(q, cap, mode=mode)
                    self.assertEqual((result.status, result.certificate, result.used),
                                     (status, cut, cap))
                    self.assertEqual(result.materialize, len(cut))
                    self.assertEqual(result.check, 5 if facts else 11)
                    original, _, _, remaining = checker.call_args.args
                    self.assertIs(original, q)
                    self.assertEqual(remaining, result.check)
                    one_short = dev.run_horn_original_arm(q, cap - 1, mode=mode)
                    self.assertEqual((one_short.status, one_short.stop,
                                      one_short.certificate, one_short.used),
                                     ("UNKNOWN", "check", None, cap - 1))
                    if mode != "suspended":
                        self.assertEqual(result, dev.run_indexed_original(q, cap, mode=mode))
                # At the first decisive cap for each input, the arm that
                # recovers a decision reverses by sign.
                cap = min(caps)
                outcomes = tuple(dev.run_horn_original_arm(q, cap, mode=m).status
                                 for m in self.modes)
                self.assertEqual(outcomes, ("UNKNOWN", "UNKNOWN", "VERIFIED") if facts
                                 else ("NONDERIVED", "UNKNOWN", "UNKNOWN"))

    def test_d_raw_bridge_does_not_pay_for_immutable_export(self):
        for facts, raw, common in (({2}, 24, 26), (set(), 31, 34)):
            q = Query(frozenset(facts), self.rules, 0)
            want = "VERIFIED" if facts else "NONDERIVED"
            self.assertEqual(run_suspended_original(q, raw), (want, raw))
            self.assertEqual(dev.run_horn_original_arm(q, raw, mode="suspended").status,
                             "UNKNOWN")
            accepted = dev.run_horn_original_arm(q, common, mode="suspended")
            self.assertEqual(accepted.materialize, common - raw)
            self.assertEqual(accepted.used, common)

    def test_d_partial_materialization_never_reaches_checker(self):
        q = Query(frozenset({2}), self.rules, 0)
        with patch.object(dev, "check_original", wraps=check_original) as checker:
            result = dev.run_horn_original_arm(q, 20, mode="suspended")
            self.assertEqual((result.status, result.stop, result.used, result.certificate),
                             ("UNKNOWN", "materialize", 20, None))
            checker.assert_not_called()
