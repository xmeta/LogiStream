"""Hand-fixed scores, independent of any trained model or evaluation."""
from fractions import Fraction as F
import unittest

from reproduction.continual_score_arithmetic_dev import summarize_scores


class ScoreArithmeticTests(unittest.TestCase):
    def test_mid_history_peak_differs_from_backward_transfer(self):
        scores = ((F(3,4),),(F(1),F(1,2)),(F(1,2),F(1,2),F(1)))
        self.assertEqual(summarize_scores(scores),
                         dict(final_average=F(2,3),final_worst=F(1,2),bwt_previous=F(-1,8),
                              bwt_all=F(-1,12),forgetting=(F(1,2),F(0),F(0)),
                              mean_forgetting_all=F(1,6),max_forgetting=F(1,2)))

    def test_positive_transfer_and_single_task(self):
        self.assertEqual(summarize_scores(((F(1,2),),(F(3,4),F(1)))),
                         dict(final_average=F(7,8),final_worst=F(3,4),bwt_previous=F(1,4),
                              bwt_all=F(1,8),forgetting=(F(0),F(0)),
                              mean_forgetting_all=F(0),max_forgetting=F(0)))
        self.assertEqual(summarize_scores(((F(2,3),),)),
                         dict(final_average=F(2,3),final_worst=F(2,3),bwt_previous=None,
                              bwt_all=F(0),forgetting=(F(0),),
                              mean_forgetting_all=F(0),max_forgetting=F(0)))

    def test_missing_or_invalid_scores_are_not_dropped(self):
        for rows in ((), ((1,),(1,)), ((1,1),), ((None,),), ((True,),),
                     ((1.0,),), ((F(-1,2),),), ((F(3,2),),)):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                summarize_scores(rows)

    def test_same_final_and_bwt_but_different_forgetting(self):
        a = ((F(80,100),),(F(95,100),F(80,100)),
             (F(80,100),F(70,100),F(90,100)))
        b = (a[0],(F(75,100),F(80,100)),a[2])
        common = dict(final_average=F(4,5),final_worst=F(7,10),
                      bwt_previous=F(-1,20),bwt_all=F(-1,30))
        self.assertEqual(summarize_scores(a),
                         dict(common,forgetting=(F(3,20),F(1,10),F(0)),
                              mean_forgetting_all=F(1,12),max_forgetting=F(3,20)))
        self.assertEqual(summarize_scores(b),
                         dict(common,forgetting=(F(0),F(1,10),F(0)),
                              mean_forgetting_all=F(1,30),max_forgetting=F(1,10)))
