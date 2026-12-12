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

    def test_contraction_boundary_all_certificates(self):
        from logistream.core.transition_core import projected_error_bound
        a=np.ones(1); b=np.full(1,2.); y=s=np.zeros((1,1)); u=np.eye(1)
        k=np.array([[1.+5e-13]])
        for fn in (lambda: budget_block(k,y,a,b,s,1e12,1e12,()),
                   lambda: projected_block(k,y,a,b,u,s,1e12),
                   lambda: projected_error_bound(k,y,a,b,u,s),
                   lambda: CertificateTree(k,y,a,b,1,u)):
            with self.assertRaises(ValueError): fn()
        k=np.ones((1,1))
        out,e,_,_,_=budget_block(k,y,a,b,s,1e12,1e12,())
        self.assertEqual(e,1e12)
        self.assertEqual(np.linalg.norm(out-replay(k,y,a,b,s+1e12)),e)
        # Near-unit tolerance is allowed only when the actual gate inequality holds.
        k=np.array([[1.+5e-13]])
        budget_block(k,y,a,np.ones(1),s,1.,1.,())
        t=CertificateTree(np.ones((1,1)),y,a,b,1,u)
        old=t.nodes.copy()
        with self.assertRaises(ValueError): t.replace(0,k[0],y[0],1.,2.)
        self.assertEqual(t.nodes,old)
        np.testing.assert_array_equal(t.keys,np.ones((1,1)))

    def test_certificate_dtype_before_assignment(self):
        t=CertificateTree(np.ones((1,1),dtype=int),np.ones((1,1),dtype=int),
                          np.ones(1,dtype=int),np.ones(1,dtype=int),1,np.eye(1))
        old=[x.copy() for x in (t.keys,t.values,t.alpha,t.beta)]; nodes=t.nodes.copy()
        for args in (([1.],[1.],1.5,2.5), (np.array([.5+2j]),[1.],1.,1.),
                     ([1.],[1.],1.,2.5)):
            with self.assertRaises(ValueError): t.replace(0,*args)
            for x,z in zip(old,(t.keys,t.values,t.alpha,t.beta),strict=True):
                np.testing.assert_array_equal(x,z)
            self.assertEqual(t.nodes,nodes)
        t.replace(0,[.5],[.25],.75,.5)
        self.assertEqual(t.alpha[0],.75)
        self.assertEqual(t.values[0,0],.25)
        self.assertEqual(t.keys[0,0],.5)

    def test_global_shape_and_replay_contract(self):
        from logistream.core.transition_core import summarize, projected_error_bound
        k=y=np.ones((1,1)); a=b=np.ones(1); u=np.eye(1); s=np.zeros((1,1))
        for fn in (lambda: CertificateTree(k,np.ones((2,1)),np.ones(2),np.ones(2),1,u),
                   lambda: CertificateTree(k,y,a,b,0,u),
                   lambda: CertificateTree(k,y,a,b,1,np.eye(2)),
                   lambda: replay(k,y,a,b,np.zeros((2,1))),
                   lambda: replay(k,np.array([[np.nan]]),a,b,s),
                   lambda: replay(k,y,a,b,np.array([[1j]])),
                   lambda: summarize(k,np.ones((2,1)),a,b),
                   lambda: projected_error_bound(k,y,a,b,np.eye(2),s)):
            with self.assertRaises(ValueError): fn()

    def test_router_denominator_overflow_and_integer_arithmetic(self):
        from logistream.experiments.routing_experiment import C,D,V
        from logistream.core.budget_router import finite_score
        order=np.random.default_rng(0).permutation(256)
        tr,va,q=order[:64],order[64:96],order[96]
        cap=C['add']+max(D.values())*V
        router=BudgetRouter(cap,early=1e-5,accept=1e-5)
        for dtype,scale in ((np.float32,1e20),(np.float64,1e154),(np.int64,10**10)):
            ytr=np.full((64,V),scale,dtype=dtype)
            yva=np.full((32,V),.99*scale,dtype=dtype)
            with self.subTest(dtype=dtype):
                r=router.predict(tr,va,q,ytr,yva)
                self.assertEqual(r['status'],'UNKNOWN')
                self.assertEqual(r['tried'],['add'])
                self.assertLessEqual(r['work'],cap)
        # A finite float64 numerator cannot legitimize an infinite denominator.
        self.assertIsNone(finite_score(np.full((1,2),9.9e153),np.full((1,2),1e154)))
        with self.assertRaises(ValueError):
            router.predict(tr,va,q,np.full((64,V),2**53+1,dtype=np.int64),np.zeros((32,V)))

    def test_all_public_constructors_validate_before_slicing(self):
        from logistream.core.transition_core import Tree, Checkpoints, ReducedCheckpoints
        from logistream.core.subspace_core import LocalTree
        k=y=np.ones((1,1)); a=b=np.ones(1); s=np.zeros((1,1)); u=np.eye(1)
        factories=(lambda k,y,a,b,block: Tree(k,y,a,b,block),
                   lambda k,y,a,b,block: Checkpoints(k,y,a,b,block,s),
                   lambda k,y,a,b,block: ReducedCheckpoints(k,y,a,b,block,s,u),
                   lambda k,y,a,b,block: LocalTree(k,y,a,b,block),
                   lambda k,y,a,b,block: CertificateTree(k,y,a,b,block,u))
        for make in factories:
            for inputs in ((k,np.ones((2,1)),np.ones(2),np.ones(2),1),
                           (k,y,a,np.ones(2),1),(k,y,a,b,True),(k,y,a,b,1.0),
                           (k,np.array([[np.nan]]),a,b,1)):
                with self.subTest(make=make,inputs=inputs), self.assertRaises(ValueError):
                    make(*inputs)
        for make in (lambda: Checkpoints(k,y,a,b,1,np.zeros((2,1))),
                     lambda: ReducedCheckpoints(k,y,a,b,1,s,np.eye(2)),
                     lambda: Tree(k,y,a,b,1,np.array([[1j]]))):
            with self.assertRaises(ValueError): make()

    def test_block_integer_boundary_and_empty(self):
        from logistream.core.transition_core import Tree, Checkpoints, ReducedCheckpoints
        from logistream.core.subspace_core import LocalTree
        s=np.ones((1,1)); u=np.eye(1)
        for n in (0,1,2,3):
            k=y=np.ones((n,1)); a=b=np.ones(n)
            for block in (1,np.int64(1),np.uint64(1)):
                ref=replay(k,y,a,b,s)
                for t in (Tree(k,y,a,b,block),Checkpoints(k,y,a,b,block,s),
                          ReducedCheckpoints(k,y,a,b,block,s,u),CertificateTree(k,y,a,b,block,u)):
                    self.assertIs(type(t.block),int)
                    if isinstance(t,Tree): np.testing.assert_allclose(t.final(s),ref)
                    elif isinstance(t,CertificateTree): self.assertEqual(t.bound(s),0.)
                    else: np.testing.assert_allclose(t.final(),ref)
                if n: np.testing.assert_allclose(LocalTree(k,y,a,b,block).final(s)[0],ref)
                else:
                    with self.assertRaises(ValueError): LocalTree(k,y,a,b,block)

    def test_public_scalar_contract(self):
        k=y=np.ones((1,1)); a=b=np.ones(1); s=np.zeros((1,1)); u=np.eye(1)
        for bad in (1+0j,np.complex128(.2+1j),True,np.bool_(False),[.1],np.array([.1]),'1',np.nan,-np.inf):
            for make in (lambda: BudgetRouter(bad),lambda: BudgetRouter(BUDGET,early=bad),
                         lambda: BudgetRouter(BUDGET,accept=bad),
                         lambda: projected_block(k,y,a,b,u,s,bad),
                         lambda: budget_block(k,y,a,b,s,bad,.1,()),
                         lambda: budget_block(k,y,a,b,s,0.,bad,()),
                         lambda: top_basis(k,1,bad)):
                with self.subTest(bad=bad,make=make), self.assertRaises(ValueError): make()
        for x in (1,np.int64(1),np.float32(1),np.float64(1),np.array(1.)):
            self.assertEqual(BudgetRouter(x).budget,1.)
            self.assertEqual(projected_block(k,y,a,b,u,s,x)[1],1.)
        self.assertEqual(BudgetRouter(BUDGET,accept=np.float64(np.inf)).accept,np.inf)
        for make in (lambda: BudgetRouter(np.inf),lambda: BudgetRouter(BUDGET,early=np.inf),
                     lambda: projected_block(k,y,a,b,u,s,np.inf),
                     lambda: budget_block(k,y,a,b,s,0.,np.inf,())):
            with self.assertRaises(ValueError): make()

    def test_mixed_sequence_loss_and_edit_boundaries(self):
        from logistream.core.numeric_contract import real_array
        from logistream.core.transition_core import Tree, Checkpoints, ReducedCheckpoints
        from logistream.core.subspace_core import LocalTree
        for x in ([2**53+1,1.0],[[1.0,2**53+1]],[True,1.0],[[1+0j,1.0]]):
            with self.assertRaises(ValueError): real_array(x)
        np.testing.assert_array_equal(real_array([2**53,1.0]),[2**53,1.])
        k=y=np.ones((2,1),dtype=int); a=b=np.ones(2,dtype=int); s=np.zeros((1,1)); u=np.eye(1)
        for t in (Tree(k,y,a,b,1),Checkpoints(k,y,a,b,1,s),
                  ReducedCheckpoints(k,y,a,b,1,s,u),LocalTree(k,y,a,b,1)):
            def final():
                if isinstance(t,Tree): return t.final(s)
                if isinstance(t,LocalTree): return t.final(s)[0]
                return t.final()
            before=final().copy()
            for args in (([1j],[1],1.,1.),([1],[1,2],1.,1.),([1],[1],True,1.)):
                with self.assertRaises(ValueError): t.replace(0,*args)
                np.testing.assert_array_equal(final(),before)
                np.testing.assert_array_equal(t.keys,k)
            t.replace(0,[.5],[.25],.75,.5)
            kk=k.astype(float); yy=y.astype(float); aa=a.astype(float); bb=b.astype(float)
            kk[0]=.5; yy[0]=.25; aa[0]=.75; bb[0]=.5
            np.testing.assert_allclose(final(),replay(kk,yy,aa,bb,s))

    def test_single_index_contract_all_editors(self):
        import copy
        from logistream.core.transition_core import Tree, Checkpoints, ReducedCheckpoints
        from logistream.core.subspace_core import LocalTree
        k=y=np.zeros((2,1)); a=np.ones(2); b=np.zeros(2); s=np.zeros((1,1))
        u=np.empty((1,0))
        def factories(k,y,a,b):
            return (Tree(k,y,a,b,1),Checkpoints(k,y,a,b,1,s),
                    ReducedCheckpoints(k,y,a,b,1,s,u),LocalTree(k,y,a,b,1),
                    CertificateTree(k,y,a,b,1,u))
        for t in factories(k,y,a,b):
            before=copy.deepcopy(vars(t))
            for bad in (True,False,np.bool_(True),np.bool_(False),np.array(1),
                        np.array([1]),np.array([True,False]),[1],slice(0,1),1.0):
                with self.subTest(cls=type(t),bad=bad), self.assertRaises(ValueError):
                    t.replace(bad,[1.],[1.],1.,.5)
                np.testing.assert_equal(vars(t),before)
            for bad in (-1,np.int64(-1),2,np.uint64(2)):
                with self.assertRaises(IndexError): t.replace(bad,[1.],[1.],1.,.5)
                np.testing.assert_equal(vars(t),before)
        for idx in (0,np.int64(1),np.uint64(1)):
            expected_k=k.copy(); expected_y=y.copy(); expected_b=b.copy()
            expected_k[int(idx)]=1.; expected_y[int(idx)]=1.; expected_b[int(idx)]=.5
            for t,ref in zip(factories(k,y,a,b),factories(expected_k,expected_y,a,expected_b),strict=True):
                t.replace(idx,[1.],[1.],1.,.5)
                np.testing.assert_equal(vars(t),vars(ref))
                if isinstance(t,CertificateTree):
                    self.assertGreaterEqual(t.bound(s),np.linalg.norm(replay(expected_k,expected_y,a,expected_b,s)))

    def test_nonfinite_composed_cache_and_rollback(self):
        import copy
        from logistream.core.transition_core import Tree, ReducedCheckpoints
        from logistream.core.subspace_core import LocalTree
        k=y=np.zeros((2,1)); a=np.array([1e200,1.]); b=np.zeros(2); s=np.zeros((1,1)); u=np.eye(1)
        for make in (lambda a: Tree(k,y,a,b,1),
                     lambda a: ReducedCheckpoints(k,y,a,b,1,s,u),
                     lambda a: LocalTree(k,y,a,b,1)):
            with self.subTest(make=make), self.assertRaises(ValueError):
                make(np.full(2,1e200))
            t=make(a); before=copy.deepcopy(vars(t))
            with self.assertRaises(ValueError): t.replace(np.int64(1),[0.],[0.],1e200,0.)
            np.testing.assert_equal(vars(t),before)
        # Full replay can remain finite even though the reduced decay is not representable.
        np.testing.assert_array_equal(replay(k,y,np.full(2,1e200),b,s),s)

    def test_reduced_nonfinite_projection_and_final(self):
        from logistream.core.transition_core import ReducedCheckpoints
        k=y=np.zeros((1,1)); a=np.array([1e200]); b=np.zeros(1)
        with self.assertRaises(ValueError):
            ReducedCheckpoints(k,y,a,b,1,np.array([[1e200]]),np.empty((1,0)))
        u=np.array([[2**-.5],[2**-.5]])
        with self.assertRaises(ValueError):
            ReducedCheckpoints(np.zeros((1,2)),y,np.ones(1),b,1,np.full((1,2),1.7e308),u)
        t=ReducedCheckpoints(k,y,np.ones(1),b,1,np.ones((1,1)),np.eye(1))
        np.testing.assert_array_equal(t.final(),[[1.]])
        # A public rebuild also rejects invalid positions without changing caches.
        for bad in (True,np.bool_(True),np.array(0),-1):
            with self.assertRaises((ValueError,IndexError)): t.rebuild(bad)
        np.testing.assert_array_equal(t.final(),[[1.]])

    def test_explicit_none_state_rejected(self):
        from logistream.core.transition_core import Checkpoints, ReducedCheckpoints
        k=y=np.zeros((1,1)); a=b=np.ones(1)
        for fn in (lambda: replay(k,y,a,b,None),lambda: Checkpoints(k,y,a,b,1,None),
                   lambda: ReducedCheckpoints(k,y,a,b,1,None,np.eye(1))):
            with self.assertRaises(ValueError): fn()
