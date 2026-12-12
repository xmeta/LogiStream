import math, unittest
import numpy as np
from logistream.experiments.routing_experiment import upper, generate, fit_scores, route, IID, X, D, C, V, MODES
from logistream.core.budget_router import BudgetRouter
from logistream.experiments.budget_experiment import BUDGET

class RoutingTests(unittest.TestCase):
    def test_binomial_inversion(self):
        for n in (1, 5, 20, 50):
            for k in range(n):
                u=upper(k,n,.05)
                self.assertAlmostEqual(sum(math.comb(n,j)*u**j*(1-u)**(n-j) for j in range(k+1)),.05,places=10)
        self.assertEqual(upper(0,0,.05),1.)
        self.assertEqual(upper(5,5,.05),1.)
    def test_lazy_equivalence(self):
        for seed in range(20):
            _,tr,va,q,y=generate(1000000+seed,IID)
            scores=fit_scores(tr,va,y)
            m,c=route(scores,'cascade_02')
            r=BudgetRouter(sum(C.values())+max(D.values())*V).predict(tr,va,q,y[tr],y[va])
            self.assertEqual(r['prediction'],int((X[m][q]@scores[m][1]).argmax()) if scores[m][0]<=.1 else None)
            self.assertAlmostEqual(r['work'],c+(D[m]*V if r['prediction'] is not None else 0))
    def test_hard_budget(self):
        for seed in range(20):
            _,tr,va,q,y=generate(1000100+seed,IID)
            for cap in (0, C['add'], BUDGET):
                r=BudgetRouter(cap).predict(tr,va,q,y[tr],y[va])
                self.assertLessEqual(r['work'],cap)
                if cap<=C['add']: self.assertEqual(r['status'],'UNKNOWN')
                self.assertNotIn('wide',r['tried'])
    def test_split_overlap(self):
        _,tr,va,q,y=generate(1000200,IID)
        with self.assertRaises(ValueError): BudgetRouter(BUDGET).predict(tr,va,int(tr[0]),y[tr],y[va])
    def test_query_label_not_accessible(self):
        _,tr,va,q,y=generate(1000300,IID)
        r=BudgetRouter(BUDGET).predict(tr,va,q,y[tr],y[va])
        y[q]=1e10
        self.assertEqual(r,BudgetRouter(BUDGET).predict(tr,va,q,y[tr],y[va]))
if __name__=='__main__': unittest.main()
