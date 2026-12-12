"""Negative and boundary tests for Phase 0 reference contracts."""
import unittest
import numpy as np
from logistream.core.subspace_core import top_basis, budget_block, projected_block
from logistream.core.transition_core import CertificateTree, replay
from logistream.core.budget_router import BudgetRouter
from logistream.experiments.routing_experiment import generate, IID
from logistream.experiments.budget_experiment import BUDGET


class Phase0Tests(unittest.TestCase):
    def test_diffuse_complement(self):
        p=np.eye(5)-np.ones((5,5))/5
        u=top_basis(p,5)
        self.assertEqual(u.shape,(5,5))
        np.testing.assert_allclose(u.T@u,np.eye(5),atol=1e-12,rtol=0)
        self.assertEqual(top_basis(p,0).shape,(5,0))
        with self.assertRaises(ValueError): top_basis(p,6)

    def test_mismatched_lengths(self):
        k=np.ones((2,1)); y=np.zeros((1,1)); a=np.array([1.,0.]); b=np.zeros(2); s=np.zeros((1,1))
        for ranks in ((),(1,)):
            with self.subTest(ranks=ranks), self.assertRaises(ValueError):
                budget_block(k,y,a,b,s,.05,.1,ranks)
        with self.assertRaises(ValueError): projected_block(k,y,a,b,np.eye(1),s,.05)
        with self.assertRaises(ValueError): replay(k,y,a,b,s)

    def test_finite_budget_and_prior(self):
        k=y=np.ones((2,1)); a=np.ones(2); b=np.zeros(2); s=np.zeros((1,1))
        with self.assertRaises(ValueError): budget_block(k,y,a,b,s,0.,float('inf'),())
        with self.assertRaises(ValueError): budget_block(k,y,a,b,s,0.,.1,(),method='prior',prior=np.array([[2.]]))
        with self.assertRaises(ValueError): budget_block(k,y,a,b,s,0.,.1,(-1,))

    def test_certificate_edit_transaction(self):
        k=np.eye(2); y=np.ones((2,1)); a=np.ones(2); b=np.ones(2); u=np.eye(2)[:,:1]
        t=CertificateTree(k,y,a,b,1,u)
        initial=[x.copy() for x in (t.keys,t.values,t.alpha,t.beta)]; nodes=t.nodes.copy()
        for args in ((k[0],y[0],-.1,1.),(k[0],np.array([np.nan]),1.,1.),(k[0],np.ones(2),1.,1.)):
            with self.assertRaises(ValueError): t.replace(0,*args)
            for old,new in zip(initial,(t.keys,t.values,t.alpha,t.beta),strict=True):
                np.testing.assert_array_equal(old,new)
            self.assertEqual(t.nodes,nodes)
        t.replace(0,k[1],y[0],1.,1.)
        k[0]=k[1]
        ref=CertificateTree(k,y,a,b,1,u)
        self.assertEqual(t.nodes,ref.nodes)

    def test_router_invalid_inputs(self):
        _,tr,va,q,y=generate(1000300,IID)
        router=BudgetRouter(BUDGET)
        for bad in (np.nan,np.inf,-np.inf):
            labels=y[tr].copy(); labels[0,0]=bad
            with self.assertRaises(ValueError): router.predict(tr,va,q,labels,y[va])
            with self.assertRaises(ValueError): BudgetRouter(BUDGET,early=bad)
            if bad!=np.inf:
                with self.assertRaises(ValueError): BudgetRouter(BUDGET,accept=bad)
        with self.assertRaises(ValueError): router.predict(tr,va,-1,y[tr],y[va])
        with self.assertRaises(ValueError): router.predict(tr.astype(float),va,q,y[tr],y[va])

    def test_router_nonfinite_intermediate(self):
        _,tr,va,q,y=generate(1000300,IID)
        for accept in (.1,float('inf')):
            with self.subTest(accept=accept), np.errstate(over='ignore',invalid='ignore'):
                result=BudgetRouter(BUDGET,accept=accept).predict(tr,va,q,y[tr]*1e200,y[va]*1e200)
                self.assertEqual(result['status'],'UNKNOWN')
                self.assertLessEqual(result['work'],BUDGET)

    def test_router_explicit_unfiltered_mode(self):
        _,tr,va,q,y=generate(1000300,IID)
        result=BudgetRouter(BUDGET,accept=float('inf')).predict(tr,va,q,y[tr],y[va])
        self.assertEqual(result['status'],'CANDIDATE')
        self.assertLessEqual(result['work'],BUDGET)
