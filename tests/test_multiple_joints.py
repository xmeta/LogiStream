"""Independent hand cases and a finite eight-ticket reference for #72."""
from fractions import Fraction as F
from itertools import combinations_with_replacement, product
import unittest

from reproduction.dependent_bounds import Model, UNIT, evaluate

HALF = F(1, 2)
ROOTS = tuple((k, (HALF, HALF)) for k in "abc")
GATES = (("q", "and", ("a", "b", "c")),)


def pair(key, x, y=None):
    return key[0], key[1], (x, x if y is None else y)


def model(*rows, **kwargs):
    return Model(ROOTS, GATES, joints=rows, **kwargs)


class JointTests(unittest.TestCase):
    def refused(self, m, reason, budget=2048):
        self.assertEqual(evaluate(m, "q", budget), {"status": "UNKNOWN", "reason": reason})

    def test_strict_tightening_and_optional_band(self):
        ab, ac = (pair(k, F(3, 8)) for k in ("ab", "ac"))
        self.assertEqual(evaluate(model(ab), "q")["exact"], (0, F(3, 8)))
        row = evaluate(model(ab, ac), "q")
        self.assertEqual(row["exact"], (F(1, 4), F(3, 8)))
        self.assertEqual(row["outer"], (0, HALF))
        self.assertEqual(row["matrix_cells"], 0)
        band = pair("bc", F(1, 4), F(5, 16))
        self.assertEqual(evaluate(model(ab, ac, band), "q")["exact"], (F(1, 4), F(5, 16)))

    def test_jointly_impossible_but_pairwise_feasible(self):
        rows = [pair(k, F(0)) for k in ("ab", "ac", "bc")]
        for i in range(3):
            self.assertEqual(evaluate(model(*rows[:i], *rows[i+1:]), "q")["exact"], (0, 0))
        self.refused(model(*rows), "inconsistent")

    def test_canonical_duplicates_and_legacy_field(self):
        ab, ac = pair("ab", HALF), pair("ac", F(1, 4))
        expected = evaluate(model(ab, ac), "q")
        self.assertEqual(expected["exact"], (F(1, 4),)*2)
        actual = model(pair("ca", F(1, 4)), ac, ab, joint=pair("ba", F(0), HALF))
        self.assertEqual(evaluate(actual, "q"), expected)
        self.refused(model(ab, pair("ba", F(0))), "inconsistent")
        self.refused(model(pair("aa", F(0))), "invalid")
        self.refused(model(pair("ax", F(0))), "invalid")
        self.refused(model(("a", "b", (0.0, 1.0))), "invalid")

    def test_caps_before_extrema_and_no_oversized_system(self):
        rows = (pair("ab", HALF), pair("ac", HALF), pair("bc", F(0), HALF))
        self.refused(model(*rows), "capacity", 11)
        self.assertEqual(evaluate(model(*rows), "q", 12)["bases"], 12)
        self.refused(model(*(rows * 3)), "capacity")
        self.refused(model(rows[0], rows[2]), "capacity")
        self.refused(Model(tuple((k, UNIT) for k in "abc"), GATES, joints=rows), "capacity")

    def test_implication_filters_worlds(self):
        ab, ac = pair("ab", HALF), pair("ac", F(1, 4))
        # Six worlds: an excluded cell must have zero mass in its stratum.
        m = model(ab, ac, implies=(("b", "c"),))
        self.refused(m, "inconsistent")
        m = model(ab, ac, implies=(("a", "b"),))
        self.assertEqual(evaluate(m, "q")["exact"], (F(1, 4),)*2)
        # Five worlds: exercise the original square LP with interval constraints.
        m = model(ab, pair("ac", F(1, 4), HALF), implies=(("a", "b"), ("a", "c")))
        row = evaluate(m, "q")
        self.assertEqual(row["exact"], (HALF, HALF))
        self.assertEqual(row["matrix_cells"], 30)
        self.refused(m, "capacity", row["bases"] - 1)

    def test_eight_ticket_world_histograms(self):
        # Enumerate unordered multisets of 8 worlds independently of the
        # geometric optimizer. All half-marginals, two or three point pairs.
        worlds = tuple(product((0, 1), repeat=3))
        attainable = {}
        for draws in combinations_with_replacement(worlds, 8):
            if any(sum(col) != 4 for col in zip(*draws)):
                continue
            counts = tuple(sum(w[i] * w[j] for w in draws) for i, j in ((0, 1), (0, 2), (1, 2)))
            for key in (counts, counts[:2]):
                attainable.setdefault(key, set()).add(F(draws.count((1, 1, 1)), 8))
        for k in (2, 3):
            for key in product(range(5), repeat=k):
                rows = [pair(name, F(v, 8)) for name, v in zip(("ab", "ac", "bc"), key)]
                if key not in attainable:
                    self.refused(model(*rows), "inconsistent")
                else:
                    values = attainable[key]
                    self.assertEqual(evaluate(model(*rows), "q")["exact"], (min(values), max(values)))
