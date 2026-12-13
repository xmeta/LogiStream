from dataclasses import replace
from fractions import Fraction as F
from itertools import combinations_with_replacement, product
import unittest

from reproduction.dependent_bounds import Model, UNIT, evaluate
from reproduction.finite_independence import Law, checked_count


BITS = tuple(product((False, True), repeat=3))
ROOTS = tuple((k, (F(1, 2),)*2) for k in "abc")
TRIPLE = Model(ROOTS, (("q", "and", tuple("abc")),),
               joints=tuple((a, b, (F(1, 4),)*2) for a, b in ("ab", "ac", "bc")))
UNIFORM = Law(TRIPLE, tuple("abc"), tuple((b, F(1, 8)) for b in BITS))


class FactorTests(unittest.TestCase):
    def refused(self, law, reason, model=TRIPLE):
        self.assertEqual(checked_count(model, "q", law), dict(status="UNKNOWN", reason=reason))

    def test_pairwise_does_not_certify_joint(self):
        # All three pair observations hold in every law below.
        for parity in (0, 1):
            law = replace(UNIFORM, rows=tuple(
                (b, F(1, 4) if sum(b) % 2 == parity else F(0)) for b in BITS))
            self.refused(law, "not_independent")
        result = checked_count(TRIPLE, "q", UNIFORM)
        self.assertEqual(result["probability"], F(1, 8))
        self.assertEqual(result["scope"], "supplied_law_only")
        self.assertEqual(evaluate(TRIPLE, "q")["exact"], (0, F(1, 4)))

    def test_columns_shared_root_and_fixed_constants(self):
        model = Model((("a", UNIT), ("b", UNIT)), (
            ("u", "and", ("a", "b")), ("v", "and", ("a", "t")),
            ("q", "or", ("u", "v", "v"))), fixed=(("t", True),))
        # P(a)=1/3, P(b)=1/4. Column b comes first, rows are reversed.
        bits = tuple(product((False, True), repeat=2))
        rows = tuple(zip(bits, (F(6, 12), F(3, 12), F(2, 12), F(1, 12))))
        law = Law(model, ("b", "a"), rows[::-1])
        result = checked_count(model, "q", law)
        self.assertEqual(result["probability"], F(1, 3))
        self.assertEqual(result["marginals"], {"a": F(1, 3), "b": F(1, 4)})
        self.assertEqual(result["cells"], 4)
        self.assertEqual(evaluate(model, "q")["exact"], UNIT)
        fixed = Model((), fixed=(("q", True),))
        r = checked_count(fixed, "q", Law(fixed, (), (((), F(1)),)))
        self.assertEqual((r["cells"], r["probability"]), (1, 1))

    def test_missing_invalid_and_unbound(self):
        for x in (True, None, replace(UNIFORM, model=replace(TRIPLE))):
            self.refused(x, "unbound")
        for cols in (tuple("aba"), tuple("abd"), tuple("ab")):
            self.refused(replace(UNIFORM, columns=cols), "columns")
        self.refused(replace(UNIFORM, rows=UNIFORM.rows[1:]), "incomplete")
        self.refused(replace(UNIFORM, rows=UNIFORM.rows*2), "capacity")
        for bits in (BITS[1], (0, False, False), (True,)):
            self.refused(replace(UNIFORM, rows=((bits, F(1, 8)),) + UNIFORM.rows[1:]), "assignment")
        for p in (F(-1), F(2), 0.125, float("nan"), True):
            self.refused(replace(UNIFORM, rows=((BITS[0], p),) + UNIFORM.rows[1:]), "invalid")
        for p, reason in ((F(1, 2**64), "capacity"), (F(0), "normalization")):
            self.refused(replace(UNIFORM, rows=((BITS[0], p),) + UNIFORM.rows[1:]), reason)
        many = replace(TRIPLE, roots=ROOTS + (("d", UNIT),))
        self.refused(replace(UNIFORM, model=many), "capacity", many)

    def test_law_must_respect_all_constraints(self):
        for model, reason in (
            (replace(TRIPLE, roots=(("a", (F(0),)*2),) + ROOTS[1:]), "marginal"),
            (replace(TRIPLE, joints=(("a", "b", (F(0),)*2),)), "joint"),
            (replace(TRIPLE, implies=(("a", "b"),)), "implication"),
            (replace(TRIPLE, opposition=("objection",)), "opposing_reports")
        ):
            self.refused(replace(UNIFORM, model=model), reason, model)

    def test_zero_mass_world_is_not_omitted(self):
        m = Model((("a", UNIT),), fixed=(("q", False),), implies=(("a", "q"),))
        law = Law(m, ("a",), (((False,), F(1)), ((True,), F(0))))
        self.assertEqual(checked_count(m, "q", law)["probability"], 0)
        self.refused(replace(law, rows=law.rows[:1]), "incomplete", m)

    def test_full_eight_ticket_grid(self):
        # Independent integer test: every coordinate/rest flattening must
        # have rank one. No multiplication of three marginals in this oracle.
        model = Model(tuple((k, UNIT) for k in "abc"), TRIPLE.gates)
        checked = accepted = 0
        for draws in combinations_with_replacement(BITS, 8):
            counts = {b: draws.count(b) for b in BITS}
            tables = [[(counts[b], counts[b[:i] + (True,) + b[i+1:]])
                       for b in BITS if not b[i]] for i in range(3)]
            independent = all(x*v == y*u for table in tables
                              for x, y in table for u, v in table)
            law = Law(model, tuple("abc"), tuple((b, F(n, 8)) for b, n in counts.items()))
            result = checked_count(model, "q", law)
            if independent:
                self.assertEqual(result["probability"], F(counts[BITS[-1]], 8))
                accepted += 1
            else:
                self.assertEqual(result, {"status": "UNKNOWN", "reason": "not_independent"})
            checked += 1
        self.assertEqual(checked, 6435)
        self.assertEqual(accepted, 123)
