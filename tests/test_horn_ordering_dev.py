"""Tiny synthetic correctness tests, not workload or performance evaluation."""
from copy import copy
from dataclasses import replace
import unittest
from unittest.mock import patch

from reproduction import horn_budget_solver as solver
from reproduction.horn_ordering_dev import (
    OrderPlan,
    run,
    run_score_receipt,
    run_zero_rule_route_receipt,
)
from reproduction.horn_original_check import check_original


RULES = ((0, (1,)), (0, (2,)), (1, (1,)), (3, ()))
IDENTITY = ((0, (0, 1)), (1, (2,)), (3, (3,)))
REVERSE = ((0, (1, 0)), (1, (2,)), (3, (3,)))
ORDER_COST = 1 + len(IDENTITY) + 2 * len(RULES)


def query(*facts):
    return solver.Query(frozenset(facts), RULES, 0)


class OrderOnlyTests(unittest.TestCase):
    def test_identity_equals_no_order_at_same_residual_budget(self):
        for q, expected in ((query(2), "VERIFIED"), (query(), "NONDERIVED")):
            complete = run(q, 128)
            self.assertEqual(complete["status"], expected)
            caps = {len(RULES), len(RULES) + 1, complete["used"] - 1,
                    complete["used"], complete["used"] + 1}
            for residual in caps:
                with self.subTest(facts=q.facts, residual=residual):
                    bare = run(q, residual)
                    ordered = run(q, residual + ORDER_COST, plan=OrderPlan(q, IDENTITY))
                    self.assertEqual(ordered.pop("order"), ORDER_COST)
                    self.assertEqual(bare.pop("order"), 0)
                    ordered["used"] -= ORDER_COST
                    self.assertEqual(ordered, bare)

    def test_invalid_ids_heads_omissions_and_query_change_abstain(self):
        q = query(2)
        self.assertIsNot(q, replace(q))
        bad = (
            OrderPlan(q, ((0, (0, 0)), *IDENTITY[1:])),       # same length; only support replaced
            OrderPlan(q, ((0, (0, True)), *IDENTITY[1:])),    # bool compares equal to ID 1
            OrderPlan(q, ((0, (0, 3)), *IDENTITY[1:])),       # valid original ID, wrong head
            OrderPlan(q, ((0, (-1, 1)), *IDENTITY[1:])),      # do not allow negative indexing
            OrderPlan(q, ((0, (0, 99)), *IDENTITY[1:])),
            OrderPlan(q, ((0, (0,)), *IDENTITY[1:])),         # ID omitted
            OrderPlan(q, IDENTITY[:-1]),                     # head omitted
            OrderPlan(q, (*IDENTITY[:2], IDENTITY[1])),       # duplicate head
            OrderPlan(q, (*IDENTITY[:2], (True, (3,)))),      # bool head
            OrderPlan(q, ((0, [0, 1]), *IDENTITY[1:])),       # mutable candidate order
            OrderPlan(replace(q), IDENTITY),                 # stale/other query identity
            None,                                           # explicit null is not the control
        )
        for plan in bad:
            with self.subTest(plan=plan):
                out = run(q, 128, plan=plan)
                self.assertEqual((out["status"], out["stop"], out["evidence"]),
                                 ("UNKNOWN", "invalid_order", None))
                self.assertEqual((out["search"], out["check"], out["original_check"],
                                  out["export"]), (0, 0, 0, 0))

    def test_order_and_original_checker_stop_with_no_certificate(self):
        q = query(2)
        plan = OrderPlan(q, IDENTITY)
        for cap, phase in ((len(RULES) - 1, "index"),
                           (len(RULES) + ORDER_COST - 1, "order"),
                           (len(RULES) + ORDER_COST, "search")):
            out = run(q, cap, plan=plan)
            self.assertEqual((out["status"], out["stop"], out["evidence"], out["used"]),
                             ("UNKNOWN", phase, None, cap))
        complete = run(q, 128, plan=plan)
        self.assertGreater(complete["original_check"], 0)
        cap = complete["used"] - complete["export"] - 1
        out = run(q, cap, plan=plan)
        self.assertEqual((out["status"], out["stop"], out["evidence"], out["used"]),
                         ("UNKNOWN", "original_check", None, cap))
        self.assertEqual(out["original_check"], complete["original_check"] - 1)

    def test_valid_nonidentity_changes_the_order_not_the_legal_candidates(self):
        q = query(1, 2)
        a = run(q, 128, plan=OrderPlan(q, IDENTITY))
        b = run(q, 128, plan=OrderPlan(q, REVERSE))
        self.assertEqual((a["status"], a["evidence"]), ("VERIFIED", (0,)))
        self.assertEqual((b["status"], b["evidence"]), ("VERIFIED", (1,)))

    def test_unchecked_duplicate_can_hide_the_only_support_from_a_shared_index(self):
        q = query(2)
        p, _, _ = solver._prepare_index(q, solver.Meter(128), build_forward=False)
        damaged = copy(p)
        damaged[0] = (0, 0)
        yes, cut = solver.suspended(q, damaged, solver.Meter(128), False)
        self.assertIs(yes, False)
        self.assertEqual(cut, {0, 1})
        self.assertTrue(solver.oracle(q))
        self.assertTrue(solver.verify(q, damaged, yes, cut, solver.Meter(128)))
        self.assertFalse(solver.verify(q, p, yes, cut, solver.Meter(128)))
        self.assertEqual(check_original(q, yes, cut, 128)[0], "INVALID")
        with patch.object(solver, "_prepare_index", return_value=(damaged, None, None)):
            out = run(q, 128)
        self.assertEqual((out["status"], out["stop"], out["evidence"]),
                         ("UNKNOWN", "original_check_rejected", None))


class ScoreReceiptTests(unittest.TestCase):
    SCORE_COST = 2 + len(IDENTITY) + 2 * len(RULES)

    def without_score(self, result):
        out = result.copy()
        out["used"] -= out.pop("score")
        out.pop("score_mode")
        out.pop("score_status")
        return out

    def check_accounting(self, result, cap):
        self.assertEqual(result["used"], sum(result[key] for key in (
            "index", "slice", "score", "order", "search", "check", "original_check", "export",
        )))
        self.assertLessEqual(result["used"], cap)

    def test_no_score_is_the_existing_control_including_zero_cap(self):
        for q in (query(2), query()):
            for cap in (0, len(RULES), 128):
                with self.subTest(facts=q.facts, cap=cap):
                    result = run_score_receipt(q, cap, mode="no_score")
                    self.assertEqual(result["score_status"], "not_requested")
                    self.assertEqual(result["score"], 0)
                    self.assertEqual(self.without_score(result), run(q, cap))
                    self.check_accounting(result, cap)

    def test_ignore_and_apply_pay_equal_tariffs_but_only_apply_reorders(self):
        q = query(1, 2)
        ignored = run_score_receipt(q, 128, mode="ignore")
        applied = run_score_receipt(q, 128, mode="apply")
        for row in (ignored, applied):
            self.assertEqual((row["score_status"], row["score"], row["order"]),
                             ("scored", self.SCORE_COST, ORDER_COST))
            self.assertEqual(row["status"], "VERIFIED")
            self.assertGreater(row["original_check"], 0)
            self.check_accounting(row, 128)
        self.assertEqual(ignored["evidence"], (0,))
        self.assertEqual(applied["evidence"], (1,))

    def test_checked_proofs_and_cuts_wait_for_the_last_export_tick(self):
        # 0 follows from 1 alone or from 1 and 2. Reversing the order selects
        # the longer body when 3 supports 1; without 3 both cut {0, 1, 3}.
        rules = ((0, (1,)), (0, (1, 2)), (1, (3,)))
        cut = frozenset({0, 1, 3})
        for mode, facts, search, check, verdict, cert in (
            ("ignore", {2, 3}, 13, 5, "VERIFIED", (2, 0)),
            ("apply", {2, 3}, 14, 6, "VERIFIED", (2, 1)),
            ("ignore", {2}, 13, 10, "NONDERIVED", cut),
            ("apply", {2}, 13, 10, "NONDERIVED", cut),
        ):
            q = solver.Query(frozenset(facts), rules, 0)
            # Three indexed rules, two buckets: score 10, order 9.
            # Both verifiers cost the same on these particular certificates.
            before_export = 3 + 10 + 9 + search + 2 * check
            for paid in range(len(cert) + 1):
                cap = before_export + paid
                with self.subTest(mode=mode, facts=facts, cap=cap):
                    row = run_score_receipt(q, cap, mode=mode)
                    self.check_accounting(row, cap)
                    self.assertEqual((row["used"], row["check"], row["original_check"],
                                      row["export"]), (cap, check, check, paid))
                    expected = ((verdict, "", cert) if paid == len(cert)
                                else ("UNKNOWN", "export", None))
                    self.assertEqual((row["status"], row["stop"], row["evidence"]), expected)

    def test_abstention_keeps_spent_cost_and_uses_one_initial_search(self):
        for q in (query(2), query()):
            full = run(q, 128)
            for residual in (len(RULES), full["used"] - 1, full["used"]):
                cap = self.SCORE_COST + residual
                expected = run(q, residual)
                with self.subTest(facts=q.facts, cap=cap), patch.object(
                    solver, "_suspended", wraps=solver._suspended,
                ) as first_search:
                    result = run_score_receipt(q, cap, mode="abstain")
                    first_search.assert_called_once()
                    self.assertEqual((result["score_status"], result["score"]),
                                     ("abstained", self.SCORE_COST))
                    self.assertEqual(self.without_score(result), expected)
                    self.check_accounting(result, cap)

    def test_exhaustion_before_score_verdict_never_falls_back(self):
        q = query(2)
        for mode in ("ignore", "apply", "abstain"):
            for cap, phase, state in (
                (len(RULES) - 1, "index", "not_started"),
                (len(RULES), "score", "incomplete"),
                (len(RULES) + self.SCORE_COST - 1, "score", "incomplete"),
            ):
                with self.subTest(mode=mode, cap=cap), patch.object(
                    solver, "_suspended", side_effect=AssertionError("must not search"),
                ):
                    result = run_score_receipt(q, cap, mode=mode)
                    self.assertEqual((result["status"], result["stop"], result["evidence"],
                                      result["score_status"], result["used"]),
                                     ("UNKNOWN", phase, None, state, cap))
                    self.assertEqual((result["order"], result["search"],
                                      result["original_check"], result["export"]), (0, 0, 0, 0))
                    self.check_accounting(result, cap)

    def test_order_validation_cap_applies_even_to_the_ignored_order(self):
        q = query(2)
        cap = len(RULES) + self.SCORE_COST + ORDER_COST - 1
        for mode in ("ignore", "apply"):
            with self.subTest(mode=mode):
                result = run_score_receipt(q, cap, mode=mode)
                self.assertEqual((result["status"], result["stop"], result["evidence"],
                                  result["score_status"], result["used"]),
                                 ("UNKNOWN", "order", None, "scored", cap))
                self.assertEqual((result["order"], result["search"]), (ORDER_COST - 1, 0))
                self.check_accounting(result, cap)


class ZeroRuleRouteReceiptTests(unittest.TestCase):
    def assert_matches_control(self, row, expected):
        suffix = row.copy()
        suffix["used"] -= suffix.pop("route_ticks")
        suffix.pop("route")
        self.assertEqual(suffix, expected)

    def test_zero_rules_classify_the_score_route_not_the_symbolic_verdict(self):
        for facts, route, verdict, evidence in (
            (frozenset({0}), "direct_initial_fact", "VERIFIED", ()),
            (frozenset({1}), "pre_score_domain_rejected", "NONDERIVED", frozenset({0})),
        ):
            q = solver.Query(facts, (), 0)
            with self.subTest(route=route), patch(
                "reproduction.horn_ordering_dev._synthetic_plan",
                side_effect=AssertionError("zero-rule routes must not score"),
            ):
                row = run_zero_rule_route_receipt(q, 64)
                self.assertEqual((row["route"], row["status"], row["evidence"]),
                                 (route, verdict, evidence))
                self.assertEqual((row["route_ticks"], row["score_status"], row["score"]),
                                 (2, "not_requested", 0))
                self.assertGreater(row["original_check"], 0)
                self.assert_matches_control(row, run_score_receipt(q, 62, mode="no_score"))

                stopped = run_zero_rule_route_receipt(q, 2)
                self.assertEqual((stopped["route"], stopped["used"], stopped["status"],
                                  stopped["stop"], stopped["evidence"]),
                                 (route, 2, "UNKNOWN", "search", None))

    def test_paid_synthetic_abstention_is_not_a_domain_rejection(self):
        q = solver.Query(frozenset({1}), ((0, (1,)),), 0)
        row = run_zero_rule_route_receipt(q, 64)
        self.assertEqual((row["route"], row["score_status"], row["score"], row["status"]),
                         ("synthetic_score_probe", "abstained", 5, "VERIFIED"))
        self.assertEqual((row["route_ticks"], row["evidence"]), (2, (0,)))
        self.assert_matches_control(row, run_score_receipt(q, 62, mode="abstain"))

        stopped = run_zero_rule_route_receipt(q, 3)
        self.assertEqual((stopped["route"], stopped["score_status"], stopped["used"],
                          stopped["stop"], stopped["status"], stopped["evidence"]),
                         ("synthetic_score_probe", "incomplete", 3, "score", "UNKNOWN", None))

    def test_route_budget_stop_does_not_start_another_stage(self):
        q = solver.Query(frozenset({0}), (), 0)
        with patch("reproduction.horn_ordering_dev.run_score_receipt",
                   side_effect=AssertionError("no successor stage")):
            for cap in (0, 1):
                with self.subTest(cap=cap):
                    row = run_zero_rule_route_receipt(q, cap)
                    self.assertEqual((row["route"], row["stop"], row["used"],
                                      row["status"], row["evidence"], row["score"]),
                                     ("unclassified", "route", cap, "UNKNOWN", None, 0))
                    self.assertEqual(row["route_ticks"], cap)
