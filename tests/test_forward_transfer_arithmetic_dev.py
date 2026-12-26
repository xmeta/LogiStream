"""Synthetic exact forward-transfer arithmetic; no training or evaluation."""
from fractions import Fraction as F
import unittest

from reproduction.forward_transfer_arithmetic_dev import forward_transfer_prior


class ForwardTransferTests(unittest.TestCase):
    def test_same_post_training_table_does_not_determine_fwt(self):
        # Both hypothetical sequences share this lower triangle of scores:
        # (4/5), (3/4,4/5), (4/5,7/10,9/10).
        # Final average=4/5, previous BWT=-1/20, forgetting=(0,1/10,0).
        # Pre-training scores are extra inputs, not inferred from the triangle.
        baseline = (F(1,2), F(2,5), F(3,5))
        self.assertEqual(forward_transfer_prior(baseline, (F(3,5), F(7,10))),
                         dict(differences=(F(1,5),F(1,10)), fwt_prior=F(3,20)))
        self.assertEqual(forward_transfer_prior(baseline, (F(1,5), F(1,2))),
                         dict(differences=(-F(1,5),-F(1,10)), fwt_prior=-F(3,20)))

    def test_single_task_and_four_task_boundary(self):
        self.assertEqual(forward_transfer_prior((1,), ()),
                         dict(differences=(), fwt_prior=None))
        self.assertEqual(forward_transfer_prior([1,0,1,F(1,2)], [1,0,F(1,2)]),
                         dict(differences=(F(1),F(-1),F(0)), fwt_prior=F(0)))

    def test_invalid_shapes_types_and_scores(self):
        cases = (((),()), ((0,)*5,(0,)*4), ("0",()), ((0,1),()),
                 ((0,), (0,)), ((0,1),1), ((True,),()), ((0,1),(False,)),
                 ((0,1),(0.5,)), ((0,1),(float("nan"),)),
                 ((0,1),(None,)), ((0,1),(F(3,2),)), ((0,-1),(0,)))
        for base,pre in cases:
            with self.subTest(base=base, pre=pre), self.assertRaises(ValueError):
                forward_transfer_prior(base,pre)
