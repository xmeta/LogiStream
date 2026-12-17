import unittest
from dataclasses import replace
from unittest.mock import patch

from reproduction import horn_common_cap_dev as common, horn_linked_attempt_dev as linked
from reproduction.horn_indexed_original_dev import run_horn_original_arm
from reproduction.horn_original_check import check_original
from tests.test_horn_linked_attempt_dev import plan


class CommonCapTests(unittest.TestCase):
    def test_six_real_routes_and_original_sign_keep_all_slots(self):
        for facts, signs in (((), ("NONDERIVED", "VERIFIED", "NONDERIVED", "VERIFIED")),
                             (plan(0).cases[2].snapshot.facts,
                              ("NONDERIVED", "VERIFIED", "VERIFIED", "VERIFIED"))):
            cases = plan(200, facts=facts).cases
            with patch.object(common, "run_generated_attempt",
                              wraps=linked.run_generated_attempt) as generated, patch.object(
                    common, "check_original", wraps=check_original) as parent:
                rows = common.compare(cases, 200)
            self.assertEqual(len(rows), 24)
            self.assertEqual(generated.call_count, 12)
            self.assertEqual(parent.call_count, 12)  # no double charge on generated rows
            self.assertEqual([(r.case_index, r.arm) for r in rows],
                             [(i, arm) for i in range(4) for arm in common.ARMS])
            for i, row in enumerate(rows):
                self.assertEqual(row.state, signs[i // 6])
                self.assertLessEqual(row.spent_known, row.cap)
                self.assertTrue(row.cost_complete)
                self.assertIsNotNone(row.certificate)
                self.assertGreater(dict(row.costs)["parent_check"], 0)
            self.assertEqual(rows[17].generation, "STARTED_FAILED")
            self.assertEqual(rows[17].route, linked.FALLBACK)
            self.assertGreater(dict(rows[17].costs)["generation"], 0)
            for idx in (3, 4, 5, 9, 10, 11, 21, 22, 23):
                self.assertEqual(rows[idx].route, linked.PRE_SCORE)
                self.assertEqual(rows[idx].generation, "NOT_STARTED")
                self.assertEqual(dict(rows[idx].costs)["generation"], 0)
                self.assertGreater(dict(rows[idx].costs)["eligibility"], 0)

    def test_direct_success_needs_residual_parent_check(self):
        for facts in ((), plan(0).cases[2].snapshot.facts):
            cases = plan(100, facts=facts).cases
            original = linked._parent_query(cases[2])
            for i, arm in enumerate(common.DIRECT):
                with self.subTest(arm=arm, facts=facts):
                    accepted = run_horn_original_arm(original, 100, mode=arm)
                    at_limit = 1 + accepted.used
                    self.assertEqual(run_horn_original_arm(original, at_limit - 1, mode=arm), accepted)
                    missing = common.compare(cases, at_limit)[12+i]
                    self.assertEqual((missing.state, missing.adapter_status, missing.stop,
                                      missing.certificate, missing.spent_known),
                                     ("UNKNOWN", accepted.status, "parent_check:UNKNOWN", None, at_limit))
                    sufficient = common.compare(cases, at_limit + accepted.check)[12+i]
                    self.assertEqual((sufficient.state, sufficient.certificate),
                                     (accepted.status, accepted.certificate))
                    self.assertEqual(dict(sufficient.costs)["arm_check"], accepted.check)
                    self.assertEqual(dict(sufficient.costs)["parent_check"], accepted.check)
                    self.assertNotIn("eligibility", dict(sufficient.costs))

    def test_zero_budget_and_cooperative_stop_distinguish_not_started(self):
        cases = plan(0).cases
        zeros = common.compare(cases, 0)
        self.assertEqual([r.state for r in zeros], ["UNKNOWN"] * 24)
        self.assertTrue(all(r.spent_known == 0 and r.cost_complete and r.certificate is None
                            for r in zeros))
        stopped = common.compare(cases, 200, stop_before=2)
        self.assertEqual([r.state for r in stopped[2:]], ["INTERRUPTED"] + ["NOT_STARTED"] * 21)
        self.assertTrue(stopped[2].cost_complete)
        self.assertFalse(stopped[3].cost_complete)

    def test_exceptions_preserve_only_returned_costs_and_unlaunched_slots(self):
        cases = plan(200).cases
        with patch.object(common, "run_horn_original_arm", side_effect=ValueError("control")):
            interrupted = common.compare(cases, 200)
        self.assertEqual((interrupted[0].state, interrupted[0].costs,
                          interrupted[0].cost_complete, interrupted[0].certificate),
                         ("EXCEPTION", (("prepare", 1),), False, None))
        self.assertIsNone(interrupted[0].adapter_status)
        self.assertEqual(interrupted[0].route, "whole")
        self.assertEqual([r.state for r in interrupted[1:]], ["NOT_STARTED"] * 23)
        with patch.object(common, "run_generated_attempt", side_effect=KeyboardInterrupt()):
            interrupted = common.compare(cases, 200)
        self.assertEqual((interrupted[3].state, interrupted[3].spent_known,
                          interrupted[3].cost_complete, interrupted[3].certificate),
                         ("INTERRUPTED", 0, False, None))
        self.assertEqual((interrupted[3].generation, interrupted[3].route,
                          interrupted[3].adapter_status, interrupted[3].score_calls,
                          interrupted[3].table_opened), (None, None, None, None, None))
        self.assertEqual([r.state for r in interrupted[4:]], ["NOT_STARTED"] * 20)

    def test_real_generated_receipt_for_reordered_rules_cap_or_profile_is_not_a_slot(self):
        cases = plan(200).cases
        own = cases[2]
        alternate = replace(own, snapshot=replace(own.snapshot, rules=own.snapshot.rules[::-1]))
        self.assertEqual(own.layer, alternate.layer)
        correct = linked.run_generated_attempt(own, 200, profile="after")
        alien = linked.run_generated_attempt(alternate, 200, profile="after")
        self.assertEqual((correct.status, alien.status), ("VERIFIED", "VERIFIED"))
        self.assertNotEqual(correct.certificate, alien.certificate)
        cases_to_reject = (alien, linked.run_generated_attempt(own, 199, profile="after"),
                           linked.run_generated_attempt(own, 200, profile="before"))
        for receipt in cases_to_reject:
            with self.subTest(cap=receipt.cap, profile=receipt.profile, other=receipt.case is not own):
                def call(case, cap, *, profile):
                    if case is own and profile == "after":
                        return receipt
                    return linked.run_generated_attempt(case, cap, profile=profile)
                with patch.object(common, "run_generated_attempt", side_effect=call) as spy:
                    rows = common.compare(cases, 200)
                self.assertEqual(len(rows), 24)
                slot = rows[16]
                self.assertEqual((slot.state, slot.stop, slot.certificate, slot.costs,
                                  slot.cost_complete),
                                 ("EXCEPTION", "generate:unbound receipt", None, (), False))
                self.assertEqual([row.state for row in rows[17:]], ["NOT_STARTED"] * 7)
                self.assertEqual(sum(item.args[0] is own and item.kwargs["profile"] == "after"
                                     for item in spy.call_args_list), 1)
