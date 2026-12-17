import unittest
from itertools import product
from fractions import Fraction
from struct import unpack

from logistream.core.hourglass_core import BARRIER, END, PAD, START, Retainer
from logistream.experiments.hourglass_experiment import generate


def sum_envelope(n, lo, hi):
    if any(type(x) is not int for x in (n, lo, hi)) or n < 0 or lo > hi:
        raise ValueError("expected a bounded integer domain")
    return n * min(0, lo), n * max(0, hi)


def signed_fits(lo, hi, width):
    return width >= 1 and -(1 << (width - 1)) <= lo <= hi < (1 << (width - 1))


def rls_slots(key_dim, value_dim):
    return value_dim * key_dim, key_dim * key_dim


class ResourceFormulaScopeTests(unittest.TestCase):
    def test_integer_extrema_and_signed_counterexample(self):
        for n, lo, hi in product(range(5), range(-3, 3), range(-3, 3)):
            if lo > hi:
                continue
            sums = {sum(xs) for size in range(n + 1)
                    for xs in product(range(lo, hi + 1), repeat=size)}
            self.assertEqual((min(sums), max(sums)), sum_envelope(n, lo, hi))
        lo, hi = sum_envelope(4, -2, 1)
        self.assertEqual((lo, hi), (-8, 4))
        self.assertFalse(signed_fits(lo, hi, (4 * 1).bit_length()))
        self.assertTrue(signed_fits(lo, hi, 4))

    def test_nonnegative_fixture_empty_and_unbounded_distinctions(self):
        lo, hi = sum_envelope(512, 0, 254)
        self.assertEqual((int(512).bit_length(), (hi - lo).bit_length(),
                          int(254).bit_length()), (10, 17, 8))
        self.assertEqual(sum_envelope(0, -9, 11), (0, 0))
        for bad in ((-1, 0, 1), (1, 2, 1), (True, 0, 1), (1, None, 9)):
            with self.assertRaises(ValueError):
                sum_envelope(*bad)
        for width in range(1, 10):
            n = 1 << width
            self.assertEqual(sum_envelope(n, 0, 0), (0, 0))
            self.assertEqual(n.bit_length(), width + 1)
            self.assertFalse(signed_fits(*sum_envelope(1, -n, 1), width))

    def test_non_square_dense_rls_update(self):
        def mv(matrix, vector):
            return tuple(sum(x*y for x, y in zip(row, vector, strict=True))
                         for row in matrix)

        def rank_one(matrix, left, right, sign):
            return tuple(tuple(cell + sign*x*y
                               for cell, y in zip(row, right, strict=True))
                         for row, x in zip(matrix, left, strict=True))

        p = ((2, 1), (1, 3))
        s = ((1, 0), (0, 2), (1, -1))
        k, v = (1, 2), (3, 1, 2)
        u = mv(p, k)
        denominator = 1 + sum(a*b for a, b in zip(k, u, strict=True))
        g = tuple(Fraction(x, denominator) for x in u)
        residual = tuple(a-b for a, b in zip(v, mv(s, k), strict=True))
        self.assertEqual((u, denominator, residual), ((4, 7), 19, (2, -3, 3)))
        p1 = rank_one(p, g, u, -1)
        s1 = rank_one(s, residual, g, 1)
        def numerators(matrix):
            return tuple(tuple(19*x for x in row) for row in matrix)
        self.assertEqual(numerators(p1), ((22, -9), (-9, 8)))
        self.assertEqual(numerators(s1), ((27, 14), (-12, 17), (31, 2)))
        self.assertEqual((sum(map(len, s1)), sum(map(len, p1))), rls_slots(2, 3))

    def test_raw_suffix_padding_boundary_and_unwritten_slot(self):
        tokens, events = generate(81000, "uniform", n=1)
        frame = (START, 45, 211, PAD, PAD, PAD, END, BARRIER)
        self.assertEqual((tuple(tokens), events), (frame, [(45, 211)]))
        cases = ((8, (PAD, PAD, END, BARRIER), {}),
                 (16, frame, {45: 211}),
                 (18, (65535, *frame), {45: 211}))
        for budget, slots, expected in cases:
            with self.subTest(budget=budget):
                raw, event = Retainer(budget, "raw_suffix"), Retainer(budget, "event_suffix")
                fmt = "<" + "H"*(budget//2)
                self.assertEqual(unpack(fmt, raw.data), (65535,)*(budget//2))
                for token in tokens:
                    raw.feed(token)
                    event.feed(token)
                self.assertEqual(unpack(fmt, raw.data), slots)
                self.assertEqual(raw.read(), expected)
                self.assertEqual(event.read(), {45: 211})


if __name__ == "__main__":
    unittest.main()
