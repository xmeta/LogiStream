"""Independent hand table and subset-enumeration arithmetic only."""
from itertools import combinations
import unittest

from reproduction.diagonal_rank_allocation_dev import compare_allocations


class DiagonalAllocationTests(unittest.TestCase):
    def test_total_and_worst_differ(self):
        result = compare_allocations((6,5),(4,4),2)
        expected = (
            ((0,0),(61,32),93,61),
            ((0,1),(61,16),77,61),
            ((0,2),(61,0),61,61),
            ((1,0),(25,32),57,32),
            ((1,1),(25,16),41,25),
            ((2,0),(0,32),32,32),
        )
        self.assertEqual(result["rows"],expected)
        self.assertEqual(result["frontier"],expected[-2:])
        self.assertEqual(result["total_minimizers"],((2,0),))
        self.assertEqual(result["worst_minimizers"],((1,1),))

    def test_subset_oracle_negative_entries_and_equal_objective_ties(self):
        a,b = (-3,1,0),(2,-2)
        def brute(d,r):
            return min(sum(d[i]**2 for i in range(len(d)) if i not in keep)
                       for keep in combinations(range(len(d)),r))
        for cap in range(len(a)+len(b)+1):
            result = compare_allocations(a,b,cap)
            expected = tuple(((ra,rb),(ea,eb),ea+eb,max(ea,eb))
                             for ra in range(len(a)+1) for rb in range(len(b)+1)
                             if ra+rb<=cap for ea,eb in ((brute(a,ra),brute(b,rb)),))
            self.assertEqual(result["rows"],expected)
        tied = compare_allocations((2,),(2,),1)
        self.assertEqual(tied["total_minimizers"],((0,1),(1,0)))
        self.assertEqual(tied["worst_minimizers"],((0,0),(0,1),(1,0)))
        self.assertEqual(tuple(r[0] for r in tied["frontier"]),((0,1),(1,0)))
        self.assertEqual(compare_allocations((2,),(2,),2)["frontier"],(((1,1),(0,0),0,0),))

    def test_invalid_inputs(self):
        for a,b,cap in (
            ((),(1,),0), ((1,)*5,(1,),0), ((True,),(1,),0),
            ((1.0,),(1,),0), ((17,),(1,),0), ((-17,),(1,),0),
            ((1,),(1,),-1), ((1,),(1,),3), ((1,),(1,),True),
            ((1,),(1,),1.0),
        ):
            with self.subTest(a=a,b=b,cap=cap),self.assertRaises(ValueError):
                compare_allocations(a,b,cap)
