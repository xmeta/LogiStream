"""Exact finite controls for the selective-risk TV annex."""
from fractions import Fraction as F
import unittest


def dist(correct, wrong, size=10):
    return (F(correct, size), F(wrong, size), F(size-correct-wrong, size))


def tv(p, q):
    return sum(abs(a-b) for a, b in zip(p, q, strict=True)) / 2


def risk(p):
    return p[1] / (p[0] + p[1])


def induced(rows, policy):
    p = [F(0), F(0), F(0)]
    for x, y, mass in rows:
        answer = policy[x]
        p[2 if answer is None else int(answer != y)] += mass
    return tuple(p)


class SelectiveRiskTVTest(unittest.TestCase):
    def test_exact_three_state_grid(self):
        cases = [dist(a, b) for a in range(11)
                 for b in range(11-a) if a+b]
        for p in cases:
            for q in cases:
                bound = min(1, tv(p, q) / max(sum(p[:2]), sum(q[:2])))
                self.assertLessEqual(abs(risk(p)-risk(q)), bound, (p, q))

    def test_sharp_for_fixed_rates_and_allowed_tv(self):
        for a in range(1, 11):
            for b in range(a, 11):
                for upper in range(b-a, 11):
                    d = min(b, upper)
                    p, q = dist(a, 0), dist(b-d, d)
                    self.assertEqual((sum(p[:2]), sum(q[:2])), (F(a, 10), F(b, 10)))
                    self.assertEqual(tv(p, q), F(d, 10))
                    self.assertLessEqual(tv(p, q), F(upper, 10))
                    self.assertEqual(risk(q)-risk(p), min(1, F(upper, b)))

    def test_edge_cases(self):
        p, q = dist(10, 0), dist(8, 2)
        self.assertEqual(tv(p, p), 0)
        self.assertEqual(risk(p)-risk(p), 0)
        self.assertEqual(tv(p, q), risk(q)-risk(p))  # both always accept
        with self.assertRaises(ZeroDivisionError):
            risk(dist(0, 0))
        p, q = dist(1, 0), dist(2, 0)
        self.assertEqual(tv(p, q), abs(sum(p[:2])-sum(q[:2])))
        self.assertGreater(tv(p, q), F(1, 20))  # proposed TV cap infeasible
        p, q = dist(1, 0), dist(0, 2)
        self.assertLess(tv(p, q), F(3, 10))  # allowed TV need not be attained
        self.assertEqual(risk(q)-risk(p), 1)

    def test_low_acceptance_amplifies_shift(self):
        p, q = dist(10, 0, 100), dist(9, 1, 100)
        self.assertEqual(sum(p[:2]), sum(q[:2]))
        self.assertEqual(tv(p, q), F(1, 100))
        self.assertEqual(risk(q)-risk(p), F(1, 10))

    def test_label_blind_tv_is_not_enough(self):
        p, q = [("x", 0, F(1))], [("x", 1, F(1))]
        self.assertEqual([(x, m) for x, _, m in p], [(x, m) for x, _, m in q])
        policy = {"x": 0}
        self.assertEqual(risk(induced(q, policy))-risk(induced(p, policy)), 1)

    def test_policy_change_is_not_covered(self):
        rows = [("a", 0, F(1, 2)), ("b", 0, F(1, 2))]
        p = induced(rows, {"a": 0, "b": None})
        q = induced(rows, {"a": None, "b": 1})
        self.assertEqual(sum(p[:2]), sum(q[:2]))
        self.assertEqual(risk(q)-risk(p), 1)
