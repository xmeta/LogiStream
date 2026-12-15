"""#205: a singleton root bucket has no alternative for this estimator to reorder."""
import unittest
from unittest.mock import patch

from reproduction import horn_plan_dev as plan
from reproduction.horn_budget_solver import Query
from reproduction.horn_original_check import check_original


GUARD_TICK = 1  # Proposed charge for inspecting the already built producer bucket.
CHILDREN = tuple((1, (atom,)) for atom in range(100, 108))
ROOT = (0, (1,))


class SingletonRootPlanningDevelopmentTests(unittest.TestCase):
    def run_checked(self, q, mode, cap):
        real = plan.verify
        checked = []

        def verify(actual, producers, positive, certificate, meter):
            self.assertIs(actual, q)
            self.assertEqual(tuple(producers[q.goal]),
                             tuple(i for i, (head, _) in enumerate(q.rules) if head == q.goal))
            result = real(actual, producers, positive, certificate, meter)
            if result:
                # An additional test-side oracle on all original rules,
                # outside the development arm's logical meter.
                expected = "VERIFIED" if positive else "NONDERIVED"
                self.assertEqual(check_original(q, positive, certificate, 128)[0], expected)
                checked.append(tuple(certificate) if positive else frozenset(certificate))
            return result

        with patch.object(plan, "verify", side_effect=verify):
            return plan.solve(q, mode, cap), checked

    def test_singleton_skip_has_no_evidence_loss_but_do_not_skip_two_occurrences(self):
        for facts, status, cert, base, check in (
            (frozenset({2, 100}), "VERIFIED", (1, 0), 49, 5),
            (frozenset({2}), "NONDERIVED", frozenset({0, 1, *range(100, 108)}), 96, 29),
        ):
            with self.subTest(status=status):
                q = Query(facts, (ROOT,) + CHILDREN, 0)
                cap = base + GUARD_TICK
                # Replay the skip arm with the proposed guard debit reserved.
                # This exercises the existing solver, not an implemented guard.
                skipped, evidence = self.run_checked(q, "A", cap - GUARD_TICK)
                self.assertEqual((skipped["status"], skipped["used"], evidence),
                                 (status, base, [cert]))
                self.assertEqual(skipped["costs"]["check"], check)
                for mode in ("B", "C"):
                    enough, planned = self.run_checked(q, mode, base + 4)
                    self.assertEqual((enough["status"], enough["used"], planned),
                                     (status, base + 4, [cert]))
                    self.assertEqual(enough["costs"]["estimate"], 4)
                    self.assertEqual({**enough["costs"], "estimate": 0}, skipped["costs"])
                    self.assert_check_exhausted(q, mode, cap)
                self.assert_check_exhausted(q, "A", cap - GUARD_TICK - 1)

        # One additional producer for the same goal (not another goal).
        # Now the unchanged planner can move the cheap witness to the front.
        q = Query(frozenset({2, 100}), (ROOT, (0, (2,))) + CHILDREN, 0)
        cap = 37 + GUARD_TICK
        planned, evidence = self.run_checked(q, "C", cap - GUARD_TICK)
        self.assertEqual((planned["status"], planned["used"], evidence),
                         ("VERIFIED", 37, [(1,)]))
        self.assertEqual((planned["costs"]["estimate"], planned["costs"]["check"]), (7, 3))
        self.assert_check_exhausted(q, "A", cap - GUARD_TICK)
        self.assert_check_exhausted(q, "C", cap - GUARD_TICK - 1)

        # Root count alone cannot predict savings: keep both producers and
        # their bodies, and reverse only their original order.
        first_cheap = Query(q.facts, q.rules[1::-1] + q.rules[2:], q.goal)
        for mode, used in (("A", 30), ("C", 37)):
            got, checked = self.run_checked(first_cheap, mode, cap - GUARD_TICK)
            self.assertEqual((got["status"], got["used"], checked), ("VERIFIED", used, [(0,)]))

    def assert_check_exhausted(self, q, mode, cap):
        got, evidence = self.run_checked(q, mode, cap)
        self.assertEqual((got["status"], got["stop"], got["used"], evidence),
                         ("UNKNOWN", "check", cap, []))
