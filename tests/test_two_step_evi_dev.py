import unittest
from fractions import Fraction as F
from reproduction import two_step_evi_dev as d


class TwoPaidReports(unittest.TestCase):
    def test_original_grid_and_published_hand_checks(self):
        expected={
            "linked": ((6,6,5,F(11,4)),(6,6,5,F(9,2)),(6,6,5,5)),
            "broken": ((6,6,5,5),)*3,
        }
        for link,rows in expected.items():
            for q,spec in zip(d.RATES,rows):
                w=d.law(link,q)
                for cap,known in enumerate(spec):
                    hand,route=d.optimize(w,cap)
                    met=d.evaluate(w,route,cap)
                    self.assertEqual((hand,met.loss),(known,known))
                    self.assertLessEqual(met.max_debit,cap)
                self.assertEqual(d.optimize(w,3,("D","A"))[0],5)
        clean=d.law("linked",F(0))
        self.assertEqual(d.best_fixed(clean,3,early_stop=False)[0],3)
        self.assertEqual(d.best_fixed(clean,3,early_stop=True)[0],F(11,4))

    def test_supplemental_optimal_early_stop_counterfactual(self):
        w=d.law("linked",F(1,2))
        # Six observation sets, eight fixed orders including the empty plan.
        self.assertEqual(len(d.schedules(3)),8)
        loss,choice=d.optimize(w,3)
        self.assertEqual((loss,choice.action),(F(9,2),"B"))
        branches=dict(choice.branches)
        self.assertEqual(tuple(branches[k].action for k in ("0","1",d.MISSING)),("A","A","D"))
        self.assertEqual(d.best_fixed(w,3,early_stop=True)[0],5)
        m=d.evaluate(w,choice,3)
        self.assertEqual((m.error,m.abstain,m.debit,m.paid_missing,m.max_debit),(F(3,40),0,3,F(1,2),3))

    def test_original_clean_policy_missingness_stress_is_not_retuned(self):
        route=d.optimize(d.law("linked",F(0)),3)[1]
        expected={"linked":(F(11,4),5,F(49,8)),"broken":(F(41,4),F(35,4),8)}
        for link,values in expected.items():
            for q,e in zip(d.RATES,values):
                m=d.evaluate(d.law(link,q),route,3)
                self.assertEqual(m.loss,e)
                self.assertEqual(m.paid_missing,F(3,4)*q)
                self.assertEqual(m.abstain,F(3,4)*q)

    def test_observation_equivalence_and_robust_lower_bound(self):
        unique={tuple(sorted(o)) for o in d.schedules(3)}
        self.assertEqual(len(unique),6)
        for q in d.RATES:
            left,right=d.law("linked",q),d.law("broken",q)
            for channels in unique:
                self.assertEqual(d.marginal(left,channels),d.marginal(right,channels))
            _,pay_d=d.optimize(right,3,fixed=("D",),early_stop=False)
            self.assertEqual((d.evaluate(left,pay_d,3).loss,d.evaluate(right,pay_d,3).loss),(5,5))
            self.assertEqual(d.optimize(right,3)[0],5)

    def test_malformed_cost_availability_or_policy_cannot_hide_debit(self):
        w=d.law("linked",F(1,2))
        for cap in (True,-1,4,F(3)):
            with self.subTest(cap=cap),self.assertRaises(ValueError):
                d.optimize(w,cap)
        for fixed in (("A","D"),("B","B"),["B"],("unknown",)):
            with self.subTest(fixed=fixed),self.assertRaises(ValueError):
                d.optimize(w,3,fixed=fixed)
        for plan in (d.Policy(True),d.Policy("B",((d.MISSING,d.Policy("B",(("0",d.Policy(0)),))),)),
                     d.Policy("B",(("0",d.Policy(0)),("0",d.Policy(1)))),
                     d.Policy("D",(("1",d.Policy("A",(("K0",d.Policy(1)),))),))):
            with self.subTest(plan=plan),self.assertRaises(ValueError):
                d.evaluate(w,plan,3)
        with self.assertRaises(ValueError):
            d.optimize(w,3,("D","D"))
        with self.assertRaises(ValueError):
            d.law("linked",0.5)
        # Under the observed missing half, debit 1 is still incurred; every
        # branch (including unregistered observations) remains in metrics.
        only=d.Policy("B",(("0",d.Policy(d.HOLD)),))
        m=d.evaluate(w,only,3)
        self.assertEqual((m.debit,m.abstain,m.paid_missing),(1,1,F(1,2)))


if __name__=="__main__":
    unittest.main()
