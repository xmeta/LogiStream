import unittest
import numpy as np
from logistream.core.transition_core import replay,summarize,apply,compose
from logistream.core.subspace_core import span,lift,LocalTree,projected_block,budget_block,defect_step,top_basis
from logistream.experiments.subspace_experiment import data

class SubspaceTests(unittest.TestCase):
    def test_lift(self):
        rng=np.random.default_rng(1); u,_=np.linalg.qr(rng.normal(size=(12,5))); old=u[:,1:4]; k=rng.normal(size=(9,3)); y=rng.normal(size=(9,4)); a=np.full(9,.9); b=np.full(9,.3); s=rng.normal(size=(4,12)); f=summarize(k,y,a,b)
        np.testing.assert_allclose(apply(f,s,old),apply(lift(f,old,u),s,u),atol=1e-12)
    def test_cross_basis_order(self):
        rng=np.random.default_rng(3); u=np.eye(5); a,b=u[:,:2],u[:,1:3]; z=np.array([[.6,.8]]); y=np.array([[1.,-2.]]); gates=np.ones(1); beta=np.array([.8]); f=summarize(z,y,gates,beta); h=summarize(z,-y,gates,beta); w=span(np.concatenate((a,b),axis=1).T); s=rng.normal(size=(2,5))
        np.testing.assert_allclose(apply(compose(lift(f,a,w),lift(h,b,w)),s,w),apply(h,apply(f,s,a),b),atol=1e-12)
        self.assertGreater(np.linalg.norm(apply(h,apply(f,s,a),b)-apply(f,apply(h,s,b),a)),.1)
    def test_tree_cap_tail_edit(self):
        k,y,a,b,s=data(9,'full',n=47,d=64); tree=LocalTree(k,y,a,b,block=8,cap=7); out,vis,raw=tree.final(s); self.assertEqual(raw,40); self.assertEqual(vis,1)
        k[-1]=k[-2]; y[-1]*=3; tree.replace(46,k[-1],y[-1],a[-1],b[-1]); np.testing.assert_allclose(tree.final(s)[0],replay(k,y,a,b,s),atol=1e-12)
        self.assertTrue(all(n is None or n[0].shape[1]<=7 for n in tree.nodes))
    def test_zero_rank(self):
        k=np.zeros((5,3)); y=np.ones((5,2)); a=np.full(5,.8); b=np.full(5,.5); s=np.ones((2,3)); t=LocalTree(k,y,a,b,block=2,cap=0); np.testing.assert_allclose(t.final(s)[0],replay(k,y,a,b,s),atol=1e-12)
    def test_defect_identity(self):
        rng=np.random.default_rng(7)
        for _ in range(80):
            u,_=np.linalg.qr(rng.normal(size=(9,3))); s=rng.normal(size=(4,9)); k=rng.normal(size=9); k/=np.linalg.norm(k); y=rng.normal(size=4); a,b=.9,.7; H=s@u; out=s-H@u.T; p=u@(u.T@k)
            d,_,_=defect_step(k,y,a,b,u,H,out,1.)
            actual=np.linalg.norm(replay([k],[y],[a],[b],s)-replay([p],[y],[a],[b],s)); self.assertAlmostEqual(d,actual,places=12)
    def test_bound_nonzero_initial_error(self):
        k,y,a,b,s=data(8,'noise',n=40); u=span(k)[:,:8]; true=s.copy(); true[0,0]+=.025; out,e,_=projected_block(k,y,a,b,u,s,.025); self.assertLessEqual(np.linalg.norm(out-replay(k,y,a,b,true)),e+1e-12)
    def test_fallback_preserves_prior_error(self):
        k,y,a,b,s=data(8,'full',n=32); out,e,r,t,_=budget_block(k,y,a,b,s,.01,.1,(1,)); self.assertIsNone(r); self.assertAlmostEqual(e,.01*np.prod(a)); np.testing.assert_allclose(out,replay(k,y,a,b,s))
    def test_prefix_independence(self):
        k,y,a,b,s=data(8,'shift',n=256); z=budget_block(k[:32],y[:32],a[:32],b[:32],s,0.,.1,(4,8,16)); k[32:]*=-1; z2=budget_block(k[:32],y[:32],a[:32],b[:32],s,0.,.1,(4,8,16)); np.testing.assert_array_equal(z[0],z2[0]); self.assertEqual(z[1:],z2[1:])
    def test_invalid(self):
        k,y,a,b,s=data(8,'full',n=32); a[0]=-1
        with self.assertRaises(ValueError): budget_block(k,y,a,b,s,0.,.1,(4,))
        a[0]=.9; y[0,0]=np.nan
        with self.assertRaises(ValueError): budget_block(k,y,a,b,s,0.,.1,())
    def test_top_basis_deterministic_completion(self):
        rng=np.random.default_rng(5); q,_=np.linalg.qr(rng.normal(size=(20,20))); k=rng.normal(size=(10,3))@q[:,:3].T
        u=top_basis(k,8); self.assertEqual(u.shape,(20,8))
        np.testing.assert_allclose(u.T@u,np.eye(8),atol=1e-12)
        np.testing.assert_allclose(u[:,:3]@(u[:,:3].T@k.T),k.T,atol=1e-12)  # span of rank-3 data kept
        np.testing.assert_allclose(u[:,3:],top_basis(k+1e-15*rng.normal(size=k.shape),8)[:,3:],atol=1e-9)  # completion ignores rounding noise
    def test_small_singular_direction_not_exact(self):
        k=np.array([[1.,0.],[1.,1e-13]]); k/=np.linalg.norm(k,axis=1,keepdims=True); y=np.array([[0.],[1.]]); a=b=np.ones(2); s=np.zeros((1,2)); t=LocalTree(k,y,a,b,block=2,cap=1); self.assertEqual(t.nodes[1][0].shape[1],1); self.assertGreater(np.linalg.norm(t.final(s)[0]-replay(k,y,a,b,s)),0.)
