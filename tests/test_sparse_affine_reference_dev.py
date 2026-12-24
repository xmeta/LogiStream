"""Synthetic, small fixed-affine reference checks for #58."""
from fractions import Fraction
import unittest

import numpy as np

from reproduction.sparse_affine_reference_dev import step


def vector(*items):
    return np.array(items, dtype=np.float64)


def rational(value):
    return Fraction.from_float(float(value))


class SparseAffineReferenceTests(unittest.TestCase):
    def checked(self, w, b, x, c, y, threshold, budget):
        newc, newy, route, cache_error, residual = result = step(
            w, b, x, c, y, threshold, budget)
        oracle = rational(b) + sum(rational(wi) * rational(xi)
                                   for wi, xi in zip(w, x))
        self.assertLessEqual(abs(rational(newy) - oracle), cache_error + residual)
        if route == "sparse":
            self.assertLessEqual(cache_error + residual, rational(budget))
        else:
            self.assertEqual(route, "refresh")
            np.testing.assert_array_equal(newc, x)
            self.assertEqual(residual, 0)
        return result

    def test_cumulative_effective_input_and_alternation(self):
        w, c, y = vector(2), vector(0), 0.0
        for t, wanted_c in zip((.25,.5,.75,.5,.25,0), (0,0,.75,.75,.75,0)):
            c, y, route, _, _ = self.checked(w, 0., vector(t), c, y, .5, 10.)
            self.assertEqual(route, "sparse")
            self.assertEqual((float(c[0]), y), (wanted_c, 2*wanted_c))

    def test_all_mask_and_budget_refresh(self):
        w, x, c = vector(2,-3), vector(.25,.25), vector(0,0)
        _, y, route, error, residual = self.checked(w, 1., x, c, 1., 0., 0.)
        self.assertEqual((y, route, error, residual), (.75, "sparse", 0, 0))
        _, y, route, _, _ = self.checked(w, 0., x, c, 0., .5, .1)
        self.assertEqual((y, route), (-.25, "refresh"))

    def test_roundoff_and_nonfinite_intermediate(self):
        w, x, c = vector(.1), vector(.1), vector(0)
        _, _, route, error, residual = self.checked(w, 0., x, c, 0., 0., 1.)
        self.assertEqual((route, residual), ("sparse", 0))
        self.assertGreater(error, 0)
        _, _, route, error, residual = self.checked(w, 0., x, c, 0., 0., 0.)
        self.assertEqual((route, residual), ("refresh", 0))
        self.assertGreater(error, 0)  # Refresh is not a zero-budget certificate.
        largest = float(np.finfo(np.float64).max)
        _, y, route, error, residual = self.checked(
            vector(1,-1),0.,vector(-largest,-largest),vector(largest,largest),0.,0.,0.)
        self.assertEqual((y, route, error, residual), (0., "refresh", 0, 0))
        with self.assertRaises(ValueError):
            step(vector(1),0.,vector(float("nan")),vector(0),0.,0.,0.)

    def test_exact_real_bound_is_not_dense_fp_equivalence(self):
        w, x, c, b = vector(1,1), vector(2**53,1), vector(2**53,0), -float(2**53)
        _, y, route, error, residual = self.checked(w,b,x,c,0.,0.,0.)
        self.assertEqual((y, route, error, residual), (1., "sparse", 0, 0))
        # Independent analytic dense float64 rounding: the sum 2**53+1
        # rounds to even 2**53 before adding the negative bias.
        dense = float(np.dot(w,x)+b)
        self.assertEqual(dense, 0.)
        self.assertNotEqual(y, dense)
