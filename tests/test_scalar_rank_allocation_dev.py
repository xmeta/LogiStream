"""Synthetic diagonal scalar allocation; no physical storage measurement."""
import unittest

from reproduction.scalar_rank_allocation_dev import compare_scalar_allocations


class ScalarAllocationTests(unittest.TestCase):
    def test_unequal_costs_change_feasible_allocations(self):
        a,b = (4,), (6,5,3,1)
        result = compare_scalar_allocations(a,b,12)
        self.assertEqual(result["rows"], (
            ((0,0),0,(16,71),87,71),
            ((0,1),9,(16,35),51,35),
            ((1,0),3,(0,71),71,71),
            ((1,1),12,(0,35),35,35)))
        self.assertEqual(result["total_minimizers"], ((1,1),))
        self.assertEqual(result["worst_minimizers"], ((0,1),(1,1)))
        self.assertNotIn((0,2), tuple(row[0] for row in compare_scalar_allocations(a,b,17)["rows"]))
        at18 = compare_scalar_allocations(a,b,18)
        self.assertIn(((0,2),18,(16,10),26,16), at18["rows"])
        self.assertEqual(at18["total_minimizers"], ((0,2),))
        self.assertEqual(at18["worst_minimizers"], ((0,2),))
        self.assertEqual(compare_scalar_allocations(a,b,0)["rows"], (((0,0),0,(16,71),87,71),))

    def test_same_dimension_equal_cost_and_ties(self):
        result = compare_scalar_allocations((2,),(-2,),3)
        self.assertEqual(result["rows"], (
            ((0,0),0,(4,4),8,4),
            ((0,1),3,(4,0),4,4),
            ((1,0),3,(0,4),4,4)))
        self.assertEqual(result["total_minimizers"], ((0,1),(1,0)))
        self.assertEqual(result["worst_minimizers"], ((0,0),(0,1),(1,0)))
        self.assertEqual(compare_scalar_allocations((2,),(-2,),6)["total_minimizers"], ((1,1),))

    def test_invalid_inputs(self):
        for a,b,cap in (((),(1,),0),((1,)*5,(1,),0),((True,),(1,),0),
                        ((1.0,),(1,),0),((17,),(1,),0),((-17,),(1,),0),
                        ((1,),(1,),-1),((1,),(1,),7),((1,),(1,),True),
                        ((1,),(1,),1.0)):
            with self.subTest(a=a,b=b,cap=cap), self.assertRaises(ValueError):
                compare_scalar_allocations(a,b,cap)
