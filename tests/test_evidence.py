import unittest
from logistream.experiments.evidence_experiment import *
from logistream.core.budget_router import BudgetRouter
class EvidenceTests(unittest.TestCase):
    def test_trace_matches_router(self):
        for i in range(100):
            _,tr,va,q,y=generate(3100000+i,IID)
            a=trace(tr,va,q,y[tr],y[va]); b=BudgetRouter(BUDGET,accept=float('inf')).predict(tr,va,q,y[tr],y[va])
            self.assertEqual((a['group'],a['prediction'],a['tried']), (b['mode'],b['prediction'],b['tried']))
            self.assertEqual(a['fit_work']+a['read_work'],b['work'])
    def test_label_independent_collection(self):
        rows=[episode(3200000+i,IID) for i in range(120)]
        p={g:None for g in G}
        for mode in ('balanced','stream'):
            a=collect(rows,p,10,mode); b=collect(shifted(rows),p,10,mode)
            self.assertEqual({g:[r['seed'] for r in a[g]] for g in G},{g:[r['seed'] for r in b[g]] for g in G})
            self.assertLessEqual(sum(map(len,a.values())),30)
    def test_unknown_and_zero_evidence(self):
        self.assertFalse(accepts({'group':'unknown','score':0},{'add':None}))
        a=audit([],{'add':None},30,'balanced',.01)
        self.assertEqual(a['labels'],0); self.assertEqual(a['cert_gate'],{}); self.assertEqual(a['alarm_gate'],{'add':None})
    def test_alarms_and_certification(self):
        p={'add':None,'schema':None}; rows=[dict(group=g,score=0,prediction=0,truth=int(g=='schema'),seed=i*2+j) for i in range(300) for j,g in enumerate(p)]
        a=audit(rows,p,100,'balanced',.001)
        self.assertEqual(a['cert_gate'],{'add':None}); self.assertTrue(a['groups']['schema']['alarm']); self.assertEqual(a['labels'],200)
    def test_small_sample_no_certificate(self):
        rows=[dict(group='add',score=0,prediction=0,truth=0,seed=i) for i in range(5)]
        a=audit(rows,{'add':None},5,'balanced',.001)
        self.assertFalse(a['groups']['add']['alarm']); self.assertFalse(a['groups']['add']['certified'])
    def test_split_overlap_rejected(self):
        _,tr,va,q,y=generate(3300000,IID)
        with self.assertRaises(ValueError): trace(tr,va,int(tr[0]),y[tr],y[va])
if __name__=='__main__': unittest.main()
