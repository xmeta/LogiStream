from dataclasses import replace
from itertools import combinations
import unittest
from unittest.mock import patch

from reproduction import counterfactual_repair_evidence_dev as dev
from reproduction import horn_suspension_original_dev as original


A, X, Y, I, B, C, D, Q, P = range(9)
RULES = ((Q, (A, B)), (Q, (A, C)), (Q, (D,)), (P, (A,)),
         (B, (I, X, Y)), (C, (I, X, Y)), (D, (I, X)))
WORLD = dev.World("dev-209-v1", frozenset((A, X, Y, I)), RULES, Q, (P,))


def assess(*removed, cap=1000):
    return dev.assess(WORLD, dev.Withdrawal(WORLD.identity(), frozenset(removed)), cap)


def full_closure(facts):
    reached = set(facts)
    while True:
        next_reached = reached | {head for head, body in RULES if set(body) <= reached}
        if next_reached == reached:
            return reached
        reached = next_reached


class RepairEvidence(unittest.TestCase):
    def test_isolated_declared_deltas_match_full_closure(self):
        for size in range(1, len(WORLD.facts) + 1):
            for removed in combinations(sorted(WORLD.facts), size):
                with self.subTest(removed=removed):
                    reached = full_closure(WORLD.facts - frozenset(removed))
                    result = assess(*removed)
                    eligible = Q not in reached and P in reached
                    self.assertEqual(result.status, "EVIDENCE_MATCH" if eligible else "REJECTED")
                    self.assertEqual(WORLD.facts, frozenset((A, X, Y, I)))
                    self.assertEqual(WORLD.rules, RULES)
        # Unsaved D preserves Q when Y is withdrawn. Both X and I can
        # suppress Q while preserving P; neither result attributes cause.
        self.assertEqual(assess(Y).checks[-2][2], "VERIFIED")
        self.assertEqual(assess(X).status, "EVIDENCE_MATCH")
        self.assertEqual(assess(I).status, "EVIDENCE_MATCH")
        self.assertEqual([row[2] for row in assess(A, X).checks[-2:]],
                         ["NONDERIVED", "NONDERIVED"])
        self.assertEqual(assess(A, X).status, "REJECTED")

    def test_two_valid_withdrawals_need_not_have_a_valid_union(self):
        # Separate synthetic world: Q needs both facts, R needs either.
        # P survives even the union, so checking only one protection is unsafe.
        R = 9
        rules = ((Q, (X, Y)), (P, (A,)), (R, (X,)), (R, (Y,)))
        for protected in ((P, R), (R, P)):
            world = dev.World("dev-209-union", frozenset((A, X, Y)), rules, Q, protected)
            for removed, r_status, verdict in (
                ((X,), "VERIFIED", "EVIDENCE_MATCH"),
                ((Y,), "VERIFIED", "EVIDENCE_MATCH"),
                ((X, Y), "NONDERIVED", "REJECTED"),
            ):
                with self.subTest(protected=protected, removed=removed):
                    candidate = dev.Withdrawal(world.identity(), frozenset(removed))
                    result = dev.assess(world, candidate, 1000)
                    expected = {Q: "NONDERIVED", P: "VERIFIED", R: r_status}
                    self.assertEqual(result.status, verdict)
                    self.assertEqual(
                        [row[:3] for row in result.checks],
                        [("original", goal, "VERIFIED") for goal in (Q, *protected)]
                        + [("delta", goal, expected[goal]) for goal in (Q, *protected)],
                    )
                    if removed == (X, Y) and protected[-1] == R:
                        # An unfinished loss check is not a verified loss.
                        low = dev.assess(world, candidate, result.ticks - 1)
                        self.assertEqual((low.status, low.ticks), ("UNKNOWN", result.ticks - 1))
                        self.assertEqual(low.checks[:-1], result.checks[:-1])
                        self.assertEqual(low.checks[-1][:3], ("delta", R, "UNKNOWN"))
                        self.assertEqual(dev.assess(world, candidate, result.ticks), result)

    def test_same_outer_cap_cannot_reset_for_last_protected_check(self):
        complete = assess(X)
        self.assertEqual(complete.status, "EVIDENCE_MATCH")
        self.assertEqual(complete.ticks, sum(row[3] for row in complete.checks))
        for cap in range(complete.ticks):
            with self.subTest(cap=cap):
                result = assess(X, cap=cap)
                self.assertEqual((result.status, result.ticks), ("UNKNOWN", cap))
        last = assess(X, cap=complete.ticks - 1)
        self.assertEqual(last.checks[-1][:3], ("delta", P, "UNKNOWN"))
        self.assertEqual(assess(X, cap=complete.ticks), complete)

    def test_invalid_candidate_binding_does_not_spend_search_budget(self):
        previous = replace(WORLD, version="previous")
        narrowed = replace(WORLD, protected=(D,))
        for candidate in (
            dev.Withdrawal(previous.identity(), frozenset((X,))),
            dev.Withdrawal(narrowed.identity(), frozenset((X,))),
            dev.Withdrawal(WORLD.identity(), frozenset((False,))),
            dev.Withdrawal(WORLD.identity(), frozenset((999,))),
        ):
            with self.subTest(candidate=candidate), patch.object(dev, "run_suspended_original") as run:
                result = dev.assess(WORLD, candidate, 1000)
                self.assertEqual((result.status, result.checks, result.ticks), ("INVALID", (), 0))
                run.assert_not_called()

    def test_lost_unsaved_producer_yields_invalid_not_repair(self):
        real_index = original.make_index

        def sliced(query, meter):
            producers, consumers, empty = real_index(query, meter)
            if query.goal == Q and Y not in query.facts:
                producers[Q].remove(2)
            return producers, consumers, empty

        with patch.object(original, "make_index", side_effect=sliced):
            result = assess(Y)
        self.assertEqual(result.status, "INVALID")
        self.assertEqual(result.checks[-1][:3], ("delta", Q, "INVALID"))

    def test_declared_protected_goal_must_have_original_support(self):
        world = replace(WORLD, protected=(99,))
        candidate = dev.Withdrawal(world.identity(), frozenset((X,)))
        result = dev.assess(world, candidate, 1000)
        self.assertEqual(result.status, "INVALID")
        self.assertEqual(result.checks[-1][:3], ("original", 99, "NONDERIVED"))
        self.assertTrue(all(row[0] == "original" for row in result.checks))

    def test_non_string_binding_never_calls_custom_equality(self):
        class Impersonator:
            def __eq__(self, rhs):
                raise AssertionError("malformed candidate equality ran")

            def __ne__(self, rhs):
                raise AssertionError("malformed candidate inequality ran")

        class StringSubclass(str):
            def __ne__(self, rhs):
                raise AssertionError("str subclass equality ran")

        for digest in (Impersonator(), StringSubclass(WORLD.identity())):
            with self.subTest(binding_type=type(digest).__name__), patch.object(
                dev, "run_suspended_original",
            ) as run:
                result = dev.assess(WORLD, dev.Withdrawal(digest, frozenset((X,))), 1000)
                self.assertEqual((result.status, result.checks, result.ticks), ("INVALID", (), 0))
                run.assert_not_called()
