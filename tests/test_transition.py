import unittest
import numpy as np
from logistream.core.transition_core import Tree,CertificateTree,replay,summarize,compose,apply,bound_compose,projected_error_bound,ReducedCheckpoints
from logistream.experiments.transition_experiment import data

class TransitionTests(unittest.TestCase):
    def test_associativity_and_order(self):
        _,U,k,y,a,b,s=data(4100,n=9)
        x,z,w=[summarize(k[i:i+3],y[i:i+3],a[i:i+3],b[i:i+3]) for i in (0,3,6)]
        np.testing.assert_allclose(apply(compose(compose(x,z),w),s),apply(compose(x,compose(z,w)),s),atol=1e-12)
        self.assertGreater(np.linalg.norm(apply(compose(x,z),s)-apply(compose(z,x),s)),1e-3)
    def test_unaligned_tail_and_arbitrary_initial_state(self):
        rng,U,k,y,a,b,s=data(4101,n=19)
        tree=Tree(k,y,a,b,5,U)
        for state in (s,np.zeros_like(s),rng.normal(size=s.shape)):
            np.testing.assert_allclose(tree.final(state),replay(k,y,a,b,state),atol=1e-12)
        y[-1]*=3; tree.replace(18,k[-1],y[-1],a[-1],b[-1]); np.testing.assert_allclose(tree.final(s),replay(k,y,a,b,s),atol=1e-12)
    def test_projection_bound_and_edit(self):
        _,U,k,y,a,b,s=data(4102,.02,n=19); t=CertificateTree(k,y,a,b,5,U)
        for j in (0,18,8):
            y[j]*=2; t.replace(j,k[j],y[j],a[j],b[j])
            self.assertAlmostEqual(t.bound(s),projected_error_bound(k,y,a,b,U,s),places=10)
            self.assertLessEqual(np.linalg.norm(Tree(k,y,a,b,5,U).final(s)-replay(k,y,a,b,s)),t.bound(s)+1e-12)
    def test_reduced_checkpoint(self):
        _,U,k,y,a,b,s=data(4103,n=19); cp=ReducedCheckpoints(k,y,a,b,5,s,U)
        y[0]*=2; cp.replace(0,k[0],y[0],a[0],b[0]); np.testing.assert_allclose(cp.final(),replay(k,y,a,b,s),atol=1e-12)
    def test_bound_rejects_invalid_gate(self):
        _,U,k,y,a,b,s=data(4104,n=3); b[0]=3
        with self.assertRaises(ValueError): CertificateTree(k,y,a,b,2,U)
    def test_basis_rejection(self):
        _,U,k,y,a,b,s=data(4105,n=3); U[:,0]*=2
        with self.assertRaises(ValueError): Tree(k,y,a,b,2,U)
    def test_bound_associativity(self):
        x=(.8,1.,2.,3.); y=(.6,4.,5.,6.); z=(.9,7.,8.,9.)
        np.testing.assert_allclose(bound_compose(bound_compose(x,y),z),bound_compose(x,bound_compose(y,z)),atol=1e-12)
    def test_full_rank_counterexample(self):
        k=np.eye(4); y=np.zeros((4,4)); a=b=np.ones(4); s=np.eye(4)
        np.testing.assert_allclose(Tree(k,y,a,b,2).final(s),0,atol=1e-12)
        self.assertAlmostEqual(np.linalg.norm(Tree(k,y,a,b,2,k[:,:1]).final(s)),np.sqrt(3))
