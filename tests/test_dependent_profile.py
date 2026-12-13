"""Deterministic checks only. Host-dependent telemetry is opt-in."""
from fractions import Fraction as F
import unittest

from reproduction.dependent_bounds import Model, evaluate
from reproduction.dependent_profile import RUN, cohort


class ProfileTests(unittest.TestCase):
    def test_checked_cohort(self):
        models, summary = cohort()
        self.assertEqual(len(models), 162)
        self.assertEqual(summary["inconsistent"], {"grid": 10, "joint": 2})
        self.assertEqual(summary["work"]["oracle"], {"allowed_worlds": 602, "bases": 6694})
        self.assertEqual(summary["work"]["interval"], {"canonical_gates": 170, "links": 62})
        for k in ("scalar", "occurrence_product"):
            self.assertEqual(summary["work"][k], {"raw_edges": 364})

    def test_constant_elimination_preserves_formula(self):
        # (True AND A) OR False = A; both constants are identities here.
        bounds = (F(1, 4), F(3, 4))
        roots = (("a", bounds),)
        gates = (("x", "and", ("a", "t")), ("q", "or", ("x", "f")))
        explicit = Model(roots + (("t", (F(1),)*2), ("f", (F(0),)*2)), gates)
        fixed = Model(roots, gates, fixed=(("t", True), ("f", False)))
        reduced = Model((("q", bounds),))
        for m, n in ((explicit, 8), (fixed, 2), (reduced, 2)):
            r = evaluate(m, "q")
            self.assertEqual(r["worlds"], n)
            self.assertEqual(r["exact"], bounds)
            self.assertEqual(r["outer"], bounds)
            for name, run in RUN.items():
                expected = bounds if name in ("oracle", "interval") else (F(1, 2),)*2
                self.assertEqual(run(m), expected)
