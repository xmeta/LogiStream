import unittest

from reproduction.horn_budget_solver import Query
from reproduction.horn_original_check import check_original


class OriginalCheckTests(unittest.TestCase):
    # A <- B, B <- A, B <- C, plus an unrelated unconditional rule.
    rules = ((0, (1,)), (1, (0,)), (1, (2,)), (9, ()))

    def test_support_added_and_withdrawn(self):
        for facts, supported in (((), False), ((2,), True), ((), False)):
            q = Query(frozenset(facts), self.rules, 0)
            self.assertEqual(check_original(q, True, [2, 0], 50)[0],
                             "VERIFIED" if supported else "INVALID")
            self.assertEqual(check_original(q, False, {0, 1, 2}, 50)[0],
                             "INVALID" if supported else "NONDERIVED")
            # Even without C as fact, a cut omitting C misses one producer.
            self.assertEqual(check_original(q, False, {0, 1}, 50)[0], "INVALID")

    def test_late_empty_producer(self):
        q = Query(frozenset(), self.rules + ((1, ()),), 0)
        self.assertEqual(check_original(q, False, {0, 1, 2}, 50), ("INVALID", 12))
        self.assertEqual(check_original(q, True, [4, 0], 50), ("VERIFIED", 4))
        self.assertEqual(check_original(q, True, [0, 4], 50)[0], "INVALID")

    def test_missing_or_malformed_evidence(self):
        q = Query(frozenset({2}), self.rules, 0)
        for proof in (None, [], [True], [-1], [4], [2], [1, 0], {0, 2}):
            self.assertEqual(check_original(q, True, proof, 50)[0], "INVALID")
        for cut in (None, set(), {1}, {False, 1}, [0, 1]):
            self.assertEqual(check_original(q, False, cut, 50)[0], "INVALID")
        self.assertEqual(check_original(q, 1, [2, 0], 50)[0], "INVALID")
        with self.assertRaises(ValueError):
            check_original(q, True, [2, 0], True)

    def test_cut_rejects_nonexact_int_before_goal_lookup(self):
        class NotAnAtom(int):
            __hash__ = int.__hash__

            def __eq__(self, other):
                raise AssertionError("unexpected comparison")

        q = Query(frozenset(), (), 0)
        self.assertEqual(check_original(q, False, {NotAnAtom(0)}, 2), ("INVALID", 2))

    def test_boundary_atoms_and_conjunction(self):
        self.assertEqual(check_original(Query(frozenset({0}), (), 0), True, [], 1),
                         ("VERIFIED", 1))
        self.assertEqual(check_original(Query(frozenset(), (), 0), False, {0}, 2),
                         ("NONDERIVED", 2))
        q = Query(frozenset({1}), ((0, (1, 2)),), 0)
        self.assertEqual(check_original(q, False, {0, 2}, 6), ("NONDERIVED", 6))
        self.assertEqual(check_original(q, True, [0], 4), ("INVALID", 4))

    def test_every_incomplete_prefix_abstains(self):
        for facts, positive, cert, cost, status in (
            ((2,), True, [2, 0], 5, "VERIFIED"),
            ((), False, {0, 1, 2}, 11, "NONDERIVED"),
        ):
            q = Query(frozenset(facts), self.rules, 0)
            for cap in range(cost):
                self.assertEqual(check_original(q, positive, cert, cap), ("UNKNOWN", cap))
            self.assertEqual(check_original(q, positive, cert, cost), (status, cost))
