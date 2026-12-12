"""Deterministic affine edit/approximation study. No trained model."""
import json,platform
import numpy as np
from logistream.core.transition_core import Tree,Checkpoints,ReducedCheckpoints,CertificateTree,replay,projected_error_bound
N,D,V,R,B=1024,64,16,8,32

def unit(x): return x/np.linalg.norm(x,axis=-1,keepdims=True)

def data(seed,noise=0.,n=N):
    rng=np.random.default_rng(seed); U=np.linalg.qr(rng.normal(size=(D,R)))[0]
    z=unit(rng.normal(size=(n,R)))@U.T; e=rng.normal(size=(n,D)); e=unit(e-(e@U)@U.T)
    k=np.sqrt(1-noise**2)*z+noise*e; y=rng.normal(size=(n,V))/np.sqrt(V)
    a=rng.uniform(.97,1.,size=n); b=rng.uniform(.1,.9,size=n); s=rng.normal(size=(V,D))*.1
    return rng,U,k,y,a,b,s

def edit_stream(seed):
    rng,U,k,y,a,b,s=data(seed); edits=[]
    for band in ('early','uniform','late'):
        for _ in range(12):
            lo,hi={'early':(0,N//8),'uniform':(0,N),'late':(7*N//8,N)}[band]
            i=int(rng.integers(lo,hi)); key=unit(rng.normal(size=(1,R)))[0]@U.T
            edits.append((band,i,key,rng.normal(size=V)/np.sqrt(V),float(rng.uniform(.97,1.)),float(rng.uniform(.1,.9))))
    return U,k,y,a,b,s,edits

def run():
    rows=[]; approx=[]; payload=None
    for seed in range(3100,3110):
        U,k,y,a,b,s,edits=edit_stream(seed)
        dense=Tree(k,y,a,b,B); sub=Tree(k,y,a,b,B,U); cp=Checkpoints(k,y,a,b,B,s); rc=ReducedCheckpoints(k,y,a,b,B,s,U)
        payload=dict(dense=dense.payload(),subspace=sub.payload(),checkpoint=cp.payload(),reduced_checkpoint=rc.payload(),reduced_keys=rc.keys.nbytes,shared_events=k.nbytes+y.nbytes+a.nbytes+b.nbytes)
        assert np.allclose(sub.final(s),replay(k,y,a,b,s),rtol=1e-10,atol=1e-10)
        for band,i,key,val,aa,bb in edits:
            k[i]=key;y[i]=val;a[i]=aa;b[i]=bb
            nd=dense.replace(i,key,val,aa,bb); ns=sub.replace(i,key,val,aa,bb);cp.replace(i,key,val,aa,bb); rc.replace(i,key,val,aa,bb)
            ref=replay(k,y,a,b,s); errs=[float(np.linalg.norm(x-ref)) for x in (dense.final(s),sub.final(s),cp.final(),rc.final())]
            assert max(errs)<1e-10 and nd==ns
            rows.append(dict(seed=seed,band=band,index=i,errors=errs,tree_combines=ns,checkpoint_replay=N-(i//B)*B,tree_leaf_events=B))
        for noise in (0.,.001,.01,.1,.5,1.):
            _,U,k,y,a,b,s=data(seed+100,noise); sub=Tree(k,y,a,b,B,U)
            ref=replay(k,y,a,b,s); pred=sub.final(s); proj=(k@U)@U.T; independent=replay(proj,y,a,b,s)
            err=float(np.linalg.norm(ref-pred)); cert=projected_error_bound(k,y,a,b,U,s); ct=CertificateTree(k,y,a,b,B,U); cached=ct.bound(s)
            assert np.isclose(cert,cached,rtol=1e-9,atol=1e-10)
            # Change one event and compare cached certificate to full scan.
            j=17; y[j]*=2; ct.replace(j,k[j],y[j],a[j],b[j]); edited_bound=ct.bound(s); edited_ref=projected_error_bound(k,y,a,b,U,s)
            assert np.isclose(edited_bound,edited_ref,rtol=1e-9,atol=1e-10)
            assert np.linalg.norm(pred-independent)<1e-10 and err<=cert+1e-10
            approx.append(dict(seed=seed,noise=noise,error=err,bound=cert,relative_error=err/float(np.linalg.norm(ref)),cached_bound=cached,edited_bound=edited_bound,edited_scan=edited_ref))
    k=np.eye(D); y=np.zeros((D,V)); a=b=np.ones(D); s=np.eye(D)[:V]
    dense=Tree(k,y,a,b,B); sub=Tree(k,y,a,b,B,np.eye(D)[:,:R])
    counter=dict(dense_rank=int(np.linalg.matrix_rank(dense.nodes[1][1]-np.eye(D))),exact_norm=float(np.linalg.norm(dense.final(s))),projected_error=float(np.linalg.norm(sub.final(s))))
    return dict(environment=dict(python=platform.python_version(),numpy=np.__version__),config=dict(N=N,D=D,V=V,R=R,B=B),payload=payload,edits=rows,approx=approx,counterexample=counter,certificate_coefficient_bytes=ct.coefficient_payload())

if __name__=='__main__': print(json.dumps(run(),indent=2))
