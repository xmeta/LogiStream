"""Hand-fixed period costs, not measurements of a GKR route."""
from fractions import Fraction as F
import unittest
from itertools import product

from reproduction.gkr_period_cost_reference_dev import period_cost, first_strict_win


class PeriodCostTests(unittest.TestCase):
    def test_initial_and_invalidation_charges_and_tie(self):
        args = (2,4,1,4,4,0)
        self.assertEqual(first_strict_win(*args), 5)
        for q, expected in (
            (0,(0,12,False)), (3,(12,15,False)),
            (4,(16,16,False)), (5,(20,17,True)),
        ):
            self.assertEqual(period_cost(q,*args), expected)
        overhead = (2,4,1,4,4,3)
        self.assertEqual(first_strict_win(*overhead), 6)
        self.assertEqual(period_cost(5,*overhead), (20,20,False))
        self.assertEqual(period_cost(6,*overhead), (24,21,True))

    def test_exact_fraction_zero_and_nonpositive_saving(self):
        args = (1,F(3,2),F(1,2),F(1,4),F(1,2),F(1,4))
        self.assertEqual(first_strict_win(*args), 2)
        self.assertEqual(period_cost(1,*args), (F(3,2),F(3,2),False))
        self.assertEqual(period_cost(2,*args), (3,2,True))
        self.assertEqual(first_strict_win(0,4,1,0,0,0), 1)
        self.assertEqual(period_cost(0,0,4,1,0,0,0), (0,0,False))
        for lookup in (4,5):
            self.assertIsNone(first_strict_win(0,4,lookup,0,0,0))
            self.assertFalse(period_cost(100,0,4,lookup,0,0,0)[2])

    def test_invalid_counts_and_costs(self):
        for args in (
            (True,0,1,0,0,0,0), (1,-1,1,0,0,0,0),
            (1,0,-1,0,0,0,0), (1,0,1,-1,0,0,0),
            (1,0,1,0,-1,0,0), (1,0,1,0,0,-1,0),
            (1,0,1,0,0,0,-1), (1,0,1.0,0,0,0,0),
            (1,F(1),1,0,0,0,0), (1,0,True,0,0,0,0),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                period_cost(*args)

    def test_exhaustive_small_integer_threshold(self):
        for u,cd,ch,cr,c0,extra in product(range(3),repeat=6):
            fixed = c0 + sum(cr for _ in range(u)) + extra
            wins = []
            for q in range(13):
                lazy = sum(cd for _ in range(q))
                eager = fixed + sum(ch for _ in range(q))
                self.assertEqual(period_cost(q,u,cd,ch,cr,c0,extra),
                                 (lazy,eager,eager < lazy))
                if eager < lazy:
                    wins.append(q)
            self.assertEqual(first_strict_win(u,cd,ch,cr,c0,extra),
                             min(wins) if wins else None)

    def test_fractional_crossings_from_independent_contrasts(self):
        tie = (3,F(3,7),F(2,7),F(4,7),F(3,7),F(2,7))
        self.assertEqual(first_strict_win(*tie), 18)
        self.assertEqual(period_cost(17,*tie), (F(51,7),F(51,7),False))
        self.assertEqual(period_cost(18,*tie), (F(54,7),F(53,7),True))
        crossing = (7,F(5,9),F(1,2),F(13,11),F(5,7),F(3,8))
        self.assertEqual(first_strict_win(*crossing), 169)
        self.assertEqual(period_cost(168,*crossing), (F(280,3),F(57511,616),False))
        self.assertEqual(period_cost(169,*crossing), (F(845,9),F(57819,616),True))
