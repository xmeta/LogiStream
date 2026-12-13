from fractions import Fraction as F
from itertools import product
import json
from pathlib import Path
import unittest

from reproduction.dependent_bounds import Model, Refusal, UNIT, evaluate
from reproduction.dependent_comparison import contrasts, report


A, B = F(3, 5), F(1, 2)
PAIR = (("a", (A, A)), ("b", (B, B)))
GATES = (("x", "and", ("a", "b")), ("y", "or", ("a", "b")))


class BoundsTests(unittest.TestCase):
    def refused(self, model, why, query="a", **kw):
        self.assertEqual(evaluate(model, query, **kw), {"status": "UNKNOWN", "reason": why})

    def test_pair_analytic_and_joint(self):
        for x, y in product((F(i, 4) for i in range(5)), repeat=2):
            m = Model((("a", (x, x)), ("b", (y, y))), GATES)
            for q, expected in (("x", (max(0, x+y-1), min(x, y))),
                                ("y", (max(x, y), min(1, x+y)))):
                row = evaluate(m, q)
                self.assertEqual(row["exact"], expected)
                self.assertEqual(row["outer"], expected)
        m = Model(PAIR, GATES, joint=("a", "b", (F(2, 5),) * 2))
        self.assertEqual(evaluate(m, "y")["exact"], (F(7, 10),) * 2)
        self.assertEqual(evaluate(m, "y")["outer"], (A, F(1)))
        self.refused(Model(PAIR, joint=("a", "b", (F(0),) * 2)), "inconsistent")

    def test_shared_subgraphs(self):
        for op in ("and", "or"):
            m = Model((("a", (F(2, 5), A)),), (("q", op, ("a", "a")),))
            self.assertEqual(evaluate(m, "q")["outer"], (F(2, 5), A))
            m = Model(PAIR, (("u", "and", ("a", "b")), ("v", "and", ("b", "a")),
                             ("q", op, ("u", "v"))))
            row = evaluate(m, "q")
            self.assertEqual(row["gates"], 1)
            self.assertEqual(row["outer"], (F(1, 10), B))
        self.refused(Model(PAIR + (PAIR[0],)), "invalid")

    def test_direction_and_chain(self):
        edges = (("a", "b"),)
        m = Model((PAIR[0], ("b", UNIT)), implies=edges)
        for key in ("outer", "exact"):
            self.assertEqual(evaluate(m, "b")[key], (A, 1))
        m = Model((("a", UNIT), ("b", (A, A))), implies=edges)
        self.assertEqual(evaluate(m, "a")["outer"], UNIT)
        self.assertEqual(evaluate(m, "a")["exact"], (0, A))
        self.refused(Model(PAIR, implies=edges), "inconsistent")
        m = Model((PAIR[0], ("b", UNIT), ("c", UNIT)), implies=(("b", "c"), *edges))
        self.assertEqual(evaluate(m, "c")["outer"], (A, 1))

    def test_fail_closed(self):
        self.refused(Model(PAIR, (("x", "and", ("x", "a")),)), "cycle_or_missing")
        self.refused(Model(PAIR, implies=(("a", "b"), ("b", "a"))), "cycle")
        self.refused(Model(PAIR, opposition=(("a", "counter-report"),)), "opposing_reports")
        for bad in [(A, B), (F(-1), B), (B, F(2)), (0.0, 1.0), (float("nan"), A)]:
            self.refused(Model((("a", bad),)), "invalid")
        self.refused(Model(PAIR), "invalid", query="missing")

    def test_limits_not_partial(self):
        m = Model(PAIR)
        n = evaluate(m, "a")["bases"]
        self.assertEqual(evaluate(m, "a", n)["status"], "OK")
        self.refused(m, "capacity", budget=n-1)
        self.refused(Model(tuple((k, UNIT) for k in "abcd")), "capacity")
        self.refused(Model(tuple((k, UNIT) for k in "abc"), joint=("a", "b", UNIT)), "capacity")
        self.refused(Model((("a", (F(1, 2**64), A)),)), "capacity")

    def test_constants_erased_without_changing_event(self):
        for value, op in ((True, "and"), (False, "or")):
            gates = (("x", op, ("a", "hard")),)
            fixed = Model(PAIR, gates, fixed=(("hard", value),))
            explicit = Model(PAIR + (("hard", (F(value),) * 2),), gates)
            for key in ("outer", "exact"):
                self.assertEqual(evaluate(fixed, "x")[key], evaluate(explicit, "x")[key])
                self.assertEqual(evaluate(fixed, "x")[key], (A, A))
        self.refused(Model((), fixed=(("a", True), ("b", False)),
                           implies=(("a", "b"),)), "inconsistent")

    def test_occurrence_product_refuses_deep_shared_dag(self):
        gates = tuple((str(i+1), "and", (str(i), str(i))) for i in range(32))
        model = Model((("0", (B, B)),), gates)
        self.assertEqual(evaluate(model, "32")["outer"], (B, B))
        with self.assertRaisesRegex(Refusal, "contrast_capacity"):
            contrasts(model, "32")

    def test_replay(self):
        path = Path(__file__).resolve().parents[1] / "results/dependent-comparison.json"
        actual = report()
        self.assertEqual(actual, json.loads(path.read_text()))
        self.assertEqual(actual["methods"]["interval"]["covers_exact"], actual["feasible"])

    def test_fixed_joint_reduction_both_orders(self):
        third = (F(1, 3),)*2
        for a, b in (("a", "b"), ("b", "a")):
            for fixed in (True, False):
                m = Model((("b", UNIT),), fixed=(("a", fixed),), joint=(a, b, third))
                if fixed:
                    row = evaluate(m, "b")
                    self.assertEqual((row["outer"], row["exact"], row["worlds"]), (third, third, 2))
                else:
                    self.refused(m, "inconsistent", query="b")
                m = Model((("b", third),), fixed=(("a", fixed),), joint=(a, b, (F(0), F(1, 2))))
                self.assertEqual(evaluate(m, "b")["exact"], third)
        for x, y in product((True, False), repeat=2):
            fixed = (("a", x), ("b", y))
            matching = Model((), fixed=fixed, joint=("a", "b", (F(x and y),)*2))
            self.assertEqual(evaluate(matching, "a")["worlds"], 1)
            self.refused(Model((), fixed=fixed, joint=("a", "b", (F(not (x and y)),)*2)),
                         "inconsistent")

    def test_reverse_upper_is_diagnostic_only(self):
        row = evaluate(Model((("a", UNIT), ("b", (A, A))), implies=(("a", "b"),)), "a")
        self.assertEqual((row["outer_role"], row["outer"]), ("forward_bound", UNIT))
        self.assertEqual((row["exact_role"], row["exact"]), ("model_diagnostic_only", (0, A)))
