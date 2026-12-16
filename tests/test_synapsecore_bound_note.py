"""Exact scalar witnesses for the §5.5 deviation-bound note (not a model)."""

import unittest
from fractions import Fraction


def _step(decay, weight):
    # One (key, value) = (1, 1), anchor 0, eta = epsilon = 1,
    # and zero auxiliary weights. Evaluate the gradient before the update.
    gradient = weight - 1
    normalized = gradient / (abs(gradient) + 1)
    mapped = (3 * normalized - normalized**3) / 2
    return decay * weight - mapped, (gradient, normalized, mapped)


class SynapseCoreBoundNoteTests(unittest.TestCase):
    def test_first_chunk_violates_literal_bound_from_zero_deviation(self):
        for decay, printed, excess in (
            (Fraction(-3), Fraction(1, 4), Fraction(7, 16)),
            (Fraction(-1, 2), Fraction(2, 3), Fraction(1, 48)),
        ):
            with self.subTest(decay=decay):
                self.assertLess(decay, 1)
                weight, trace = _step(decay, Fraction(0))
                self.assertEqual(trace, (-1, Fraction(-1, 2), Fraction(-11, 16)))
                self.assertEqual(weight, Fraction(11, 16))
                self.assertEqual(1 / (1 - decay), printed)
                self.assertEqual(abs(weight) - printed, excess)

    def test_negative_expansion_seed_and_recurrence_witness(self):
        decay = Fraction(-3)
        weight, _ = _step(decay, Fraction(0))
        half = Fraction(1, 2)
        self.assertEqual(abs(weight) - half, Fraction(3, 16))
        # Small exact regression; the note proves the all-chunk inequality.
        for chunk in range(2, 6):
            previous = weight
            weight, (_, _, mapped) = _step(decay, previous)
            self.assertLessEqual(abs(mapped), 1)
            self.assertGreaterEqual(abs(weight), 3 * abs(previous) - 1)
            self.assertGreaterEqual(abs(weight) - half, 3 ** (chunk - 1) * Fraction(3, 16))

    def test_corrected_geometric_bound_on_signed_and_nonnegative_decay(self):
        for decay in (Fraction(-1, 2), Fraction(0), Fraction(1, 2)):
            with self.subTest(decay=decay):
                weight = Fraction(0)
                rho = abs(decay)
                for chunk in range(1, 6):
                    weight, _ = _step(decay, weight)
                    upper = (1 - rho**chunk) / (1 - rho)
                    self.assertLessEqual(abs(weight), upper)
                    if decay >= 0:
                        self.assertEqual(upper, (1 - decay**chunk) / (1 - decay))
