import unittest
from unittest.mock import patch

from reproduction import horn_budget_solver as solver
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

    def test_declared_premises_do_not_borrow_ambient_facts(self):
        # A checked proof of q in the ambient world is not evidence for q <- b.
        b, u, middle, q = range(4)
        original = ((middle, (u,)), (q, (middle,)))
        expansion = (0, 1)
        right_guard = Query(frozenset({u}), original, q)
        wrong_guard = Query(frozenset({b}), original, q)
        ambient = Query(frozenset({b, u}), original, q)
        self.assertEqual(check_original(right_guard, True, expansion, 4), ("UNKNOWN", 4))
        self.assertEqual(check_original(right_guard, True, expansion, 5), ("VERIFIED", 5))
        self.assertEqual(check_original(ambient, True, expansion, 5), ("VERIFIED", 5))
        self.assertEqual(check_original(wrong_guard, True, expansion, 5), ("INVALID", 3))

        # With only b, adding the unsound shortcut would defeat the original cut.
        cut = frozenset({u, middle, q})
        self.assertEqual(check_original(wrong_guard, False, cut, 8), ("NONDERIVED", 8))
        changed = Query(wrong_guard.facts, original + ((q, (b,)),), q)
        self.assertEqual(check_original(changed, False, cut, 10), ("INVALID", 10))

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

    def test_residual_proof_on_the_recheck_budget_boundary(self):
        # #209: hypothetical candidate only; no live repair API or ledger.
        a, b, g, k, h, q, p = range(7)
        rules = ((q, (a,)), (h, (b,)), (q, (h, g)), (p, (k,)))
        source = Query(frozenset({a, b, g, k}), rules, q)
        candidate = Query(source.facts - {a}, source.rules, q)
        stored = (0,)
        residual = (1, 2)

        # Assess against the entire unchanged rule set, not archived witnesses.
        self.assertEqual(check_original(source, True, stored, 3), ("VERIFIED", 3))
        self.assertEqual(check_original(candidate, True, stored, 3), ("INVALID", 3))
        self.assertEqual(check_original(candidate, False, {a, q}, 32)[0], "INVALID")
        self.assertEqual(check_original(candidate, True, residual, 5), ("UNKNOWN", 5))
        self.assertEqual(check_original(candidate, True, residual, 6), ("VERIFIED", 6))

        with patch.object(solver, "verify", wraps=solver.verify) as called:
            low = solver.run(candidate, "indexed", 34)
            high = solver.run(candidate, "indexed", 35)
        self.assertEqual(
            (low["status"], low["stop"], low["used"], low["check"]),
            ("UNKNOWN", "check", 34, 5),
        )
        self.assertEqual(
            (high["status"], high["stop"], high["used"], high["check"]),
            ("VERIFIED", "", 35, 6),
        )
        self.assertEqual((low["index"], low["search"]), (9, 20))
        self.assertEqual((high["index"], high["search"]), (9, 20))
        self.assertEqual(called.call_count, 2)
        for call in called.call_args_list:
            searched, _, positive, proof, _ = call.args
            self.assertIs(searched, candidate)
            self.assertIs(positive, True)
            self.assertEqual(tuple(proof), residual)

        # Q still has a proof, so this is not a valid repair even though P survives.
        for facts in (source.facts, candidate.facts):
            preserved = Query(facts, rules, p)
            self.assertEqual(check_original(preserved, True, (3,), 3), ("VERIFIED", 3))
        self.assertEqual(source.facts, frozenset({a, b, g, k}))
        self.assertIs(candidate.rules, source.rules)
