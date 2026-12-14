"""Focused synthetic regressions for the opt-in suspended index control."""
import unittest
from unittest.mock import ANY, patch

from reproduction import horn_budget_solver as solver
from reproduction.horn_original_check import check_original


class ProducerOnlyTests(unittest.TestCase):
    OTHER = ("indexed", "slice_resume", "slice_restart", "goal_cut",
             "slice_goal_cut", "goal_cut_or_indexed")

    def test_only_suspended_can_opt_in_and_defaults_use_full_index(self):
        q = solver.Query(frozenset({1}), ((0, (1,)), (0, (2,))), 0)
        for route in (*self.OTHER, "suspended"):
            with self.subTest(route=route), patch.object(
                    solver, "_prepare_index", wraps=solver._prepare_index) as prepare:
                baseline = solver.run(q, route, 100)
                prepare.assert_called_once_with(q, ANY, build_forward=True)
                self.assertEqual(baseline, solver.run(q, route, 100, producer_only=False))
                if route != "suspended":
                    with self.assertRaises(ValueError):
                        solver.run(q, route, 100, producer_only=True)
        for flag in (1, None, "true"):
            with self.assertRaises(ValueError):
                solver.run(q, "suspended", 100, producer_only=flag)

    def test_index_keeps_original_rids_duplicate_premises_and_empty_producers(self):
        q = solver.Query(frozenset({6}), ((0, (6, 6)), (1, ()), (0, (7,))), 0)
        a, b = solver.Meter(100), solver.Meter(100)
        full, consumers, empty = solver.make_index(q, a)
        lean, skipped_consumers, skipped_empty = solver._prepare_index(q, b, build_forward=False)
        self.assertEqual(dict(full), {0: [0, 2], 1: [1]})
        self.assertEqual(list(lean.items()), list(full.items()))
        self.assertEqual(dict(consumers), {6: [0, 0], 7: [2]})
        self.assertEqual(empty, [1])
        self.assertIsNone(skipped_consumers)
        self.assertIsNone(skipped_empty)
        self.assertEqual((a.costs["index"], b.costs["index"]), (6, 3))

    def observed(self, q, cap, opt_in, short=False):
        candidates = []
        original = solver.verify

        def check(q, prod, positive, cert, meter):
            candidates.append((positive, tuple(cert) if positive else tuple(sorted(cert))))
            return original(q, prod, positive, cert, meter)

        with patch.object(solver, "verify", side_effect=check):
            out = solver.run(q, "suspended", cap, short_first=short, producer_only=opt_in)
        return out, candidates

    def test_raw_cap_no_loss_and_shifted_query_charge_and_evidence_agree(self):
        rules = ((0, (1, 2)), (0, (3,)), (1, (2, 2)), (2, (1,)),
                 (2, (8,)), (3, (1,)), (9, ()), (100, (6, 6)))
        p = sum(len(body) for _, body in rules)
        for support, short in ((False, False), (False, True), (True, False), (True, True)):
            with self.subTest(support=support, short=short):
                q = solver.Query(frozenset({6, 8} if support else {6}),
                                 rules[::-1] if short else rules, 0)
                old, baseline_evidence = self.observed(q, 512, False, short)
                new, candidate_evidence = self.observed(q, 512, True, short)
                expected = "VERIFIED" if support else "NONDERIVED"
                self.assertEqual(old["status"], expected)
                self.assertEqual(new["status"], expected)
                self.assertEqual((old["index"], new["index"]), (len(rules)+p, len(rules)))
                self.assertEqual(old["used"]-new["used"], p)
                self.assertEqual(candidate_evidence, baseline_evidence)
                positive, cert = candidate_evidence[0]
                self.assertEqual(check_original(q, positive, list(cert) if positive else set(cert), 512)[0],
                                 expected)
                for cap in range(old["used"]+2):
                    full = solver.run(q, "suspended", cap, short_first=short)
                    lean = solver.run(q, "suspended", cap, short_first=short, producer_only=True)
                    self.assertIn(lean["status"], ("UNKNOWN", expected))
                    if full["status"] != "UNKNOWN":
                        self.assertEqual(lean["status"], full["status"])
                    if cap >= len(rules)+p:
                        full, cert_a = self.observed(q, cap, False, short)
                        lean, cert_b = self.observed(q, cap-p, True, short)
                        full["index"] -= p
                        full["used"] -= p
                        self.assertEqual((lean, cert_b), (full, cert_a))
                one_short = solver.run(q, "suspended", new["used"]-1,
                                       short_first=short, producer_only=True)
                self.assertEqual(one_short["status"], "UNKNOWN")

    def test_original_empty_alternative_invalidates_a_previous_cut(self):
        q = solver.Query(frozenset(), ((0, (1,)), (1, (0,))), 0)
        old, evidence = self.observed(q, 100, True)
        self.assertEqual(old["status"], "NONDERIVED")
        positive, cert = evidence[0]
        self.assertIs(positive, False)
        changed = solver.Query(q.facts, q.rules + ((0, ()),), q.goal)
        m = solver.Meter(100)
        prod, _, _ = solver._prepare_index(changed, m, build_forward=False)
        m.phase = "check"
        self.assertFalse(solver.verify(changed, prod, False, set(cert), m))
        self.assertEqual(check_original(changed, False, set(cert), 100)[0], "INVALID")
        self.assertEqual(solver.run(changed, "suspended", 100, producer_only=True)["status"],
                         "VERIFIED")
