"""Deterministic synthetic benchmarks; data-generation basis never passed to methods."""
import json,sys
import numpy as np
from logistream.core.transition_core import replay,Tree
from logistream.core.subspace_core import LocalTree,projected_block,budget_block,span

def data(seed,kind,n=512,d=64,v=16,block=32):
    rng=np.random.default_rng(seed); Q,_=np.linalg.qr(rng.normal(size=(d,d))); k=[]
    for i in range(n):
        if kind=='stable': u=Q[:,:8]
        elif kind=='shift': u=Q[:,8*((i//128)%4):8*((i//128)%4+1)]
        elif kind=='rank_change': u=Q[:,:([4,8,16,32][i//128%4])]
        elif kind=='noise': u=Q[:,:8]
        elif kind=='full': u=Q
        else: raise ValueError(kind)
        x=u@rng.normal(size=u.shape[1]); x/=np.linalg.norm(x)
        if kind=='noise': x+=.01*rng.normal(size=d)/np.sqrt(d); x/=np.linalg.norm(x)
        k.append(x)
    return np.array(k),rng.normal(size=(n,v))/np.sqrt(v),rng.uniform(.97,1.,n),rng.uniform(.2,.8,n),rng.normal(size=(v,d))*.03

def main():
    rows=[]; bounds=[]
    for seed in range(10):
        for kind in ('stable','shift','rank_change','full'):
            k,y,a,b,s=data(83000+seed,kind); rng=np.random.default_rng(84000+seed)
            methods={f'cap{cap}':LocalTree(k,y,a,b,cap=cap) for cap in (8,16,32)}
            methods['leaves16']=LocalTree(k,y,a,b,cap=16,merge=False)
            methods['dense']=Tree(k,y,a,b,32)
            edits=rng.integers(0,len(k),12)
            for j,i in enumerate(edits):
                # replace value only half the time; new direction can increase local rank
                if j%2: k[i]=rng.normal(size=k.shape[1]); k[i]/=np.linalg.norm(k[i])
                y[i]=rng.normal(size=y.shape[1])/np.sqrt(y.shape[1]); ref=replay(k,y,a,b,s)
                for name,m in methods.items():
                    m.replace(int(i),k[i],y[i],a[i],b[i]); out,vis,raw=m.final(s) if name!='dense' else (m.final(s),1,0)
                    err=float(np.linalg.norm(out-ref)); assert err<1e-9
                    rows.append(dict(seed=seed,kind=kind,edit=j,method=name,err=err,visits=vis,raw=raw,payload=m.payload()))
        for kind in ('stable','shift','rank_change','noise','full'):
            k,y,a,b,s=data(85000+seed,kind); block=32; eps=.1
            _,_,vt=np.linalg.svd(k[:block],full_matrices=False); frozen=vt[:8].T
            for method in ('frozen8','lagged8','local8','adaptive','fixed_safe','local8_safe','local16_safe'):
                st=s.copy(); ref=s.copy(); E=0.; prior=frozen; maxerr=0.
                for j in range(0,len(k),block):
                    sl=slice(j,j+block); K,Y,A,B=k[sl],y[sl],a[sl],b[sl]; ref=replay(K,Y,A,B,ref)
                    if method in ('adaptive','fixed_safe','local8_safe','local16_safe'):
                        st,E,rank,trials,old=budget_block(K,Y,A,B,st,E,eps,(4,8,16) if method=='adaptive' else (16,) if method=='local16_safe' else (8,),method='prior' if method=='fixed_safe' else 'adaptive',prior=frozen)
                    else:
                        if method=='local8': _,_,vt=np.linalg.svd(K,full_matrices=False); u=vt[:8].T
                        elif method=='lagged8': u=prior
                        else: u=frozen
                        st,E,old=projected_block(K,Y,A,B,u,st,E); rank=8; trials=1
                    if method=='lagged8': _,_,vt=np.linalg.svd(K,full_matrices=False); prior=vt[:8].T
                    err=float(np.linalg.norm(st-ref)); assert err<=E+1e-9
                    if method in ('adaptive','fixed_safe','local8_safe','local16_safe'): assert E<=eps+1e-12
                    bounds.append(dict(seed=seed,kind=kind,method=method,block=j//block,rank=rank,trials=trials,error=err,bound=E,input_bound=old))
    print(json.dumps({'tree':rows,'bounds':bounds},allow_nan=False))
if __name__=='__main__': main()
