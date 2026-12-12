"""Exploratory timing; includes basis inference and certificate trials."""
import json,time,platform,sys
import numpy as np
from logistream.core.transition_core import replay,Tree,Checkpoints
from logistream.core.subspace_core import LocalTree,budget_block
from logistream.experiments.subspace_experiment import data

def ms(fn):
    t=time.perf_counter_ns(); result=fn(); return result,(time.perf_counter_ns()-t)/1e6

def main():
    result={'environment':{'python':sys.version,'numpy':np.__version__,'platform':platform.platform()},'tree':[],'router':[]}
    for seed in range(5):
        for kind in ('stable','shift','rank_change','full'):
            k,y,a,b,s=data(87000+seed,kind); rng=np.random.default_rng(88000+seed); edits=[]
            for j,i in enumerate(rng.integers(0,len(k),24)):
                key=k[i].copy() if j%2==0 else rng.normal(size=k.shape[1]); key/=np.linalg.norm(key)
                edits.append((int(i),key,rng.normal(size=y.shape[1])/np.sqrt(y.shape[1])))
            for name in ('replay','cp','dense','local8','local16','local32','leaf16'):
                K=k.copy();Y=y.copy()
                def build():
                    if name=='replay':return None
                    if name=='cp':return Checkpoints(K,Y,a,b,32,s)
                    if name=='dense':return Tree(K,Y,a,b,32)
                    return LocalTree(K,Y,a,b,32,cap=int(name[5:]) if name.startswith('local') else 16,merge=name!='leaf16')
                obj,t=ms(build); lat=[]; errors=[]; payload=[]
                for i,key,val in edits:
                    K[i]=key;Y[i]=val
                    def update():
                        if obj is None:return replay(K,Y,a,b,s)
                        obj.replace(i,key,val,a[i],b[i]); return obj.final(s)[0] if isinstance(obj,LocalTree) else (obj.final() if name=='cp' else obj.final(s))
                    out,dt=ms(update); lat.append(dt); errors.append(float(np.linalg.norm(out-replay(K,Y,a,b,s))));payload.append(0 if obj is None else obj.payload())
                assert max(errors)<1e-9
                result['tree'].append(dict(seed=seed,kind=kind,method=name,build_ms=t,latencies_ms=lat,errors=errors,payload=payload))
        for kind in ('stable','shift','rank_change','noise','full'):
            k,y,a,b,s=data(89000+seed,kind)
            for name in ('replay','fixed_safe','local8_safe','local16_safe','adaptive'):
                st=s.copy(); E=0.; dt=[]; ranks=[]; errs=[]; ref=s.copy(); prior=None
                for j in range(0,len(k),32):
                    sl=slice(j,j+32); K,Y,A,B=k[sl],y[sl],a[sl],b[sl]
                    def advance():
                        nonlocal prior
                        if name=='replay': return replay(K,Y,A,B,st),0.,None
                        if name=='fixed_safe' and prior is None: prior=np.linalg.svd(K,full_matrices=False)[2][:8].T
                        r=(4,8,16) if name=='adaptive' else (16,) if name=='local16_safe' else (8,)
                        q,e,rank,_,_=budget_block(K,Y,A,B,st,E,.1,r,method='prior' if name=='fixed_safe' else 'adaptive',prior=prior)
                        return q,e,rank
                    (st,E,rank),t=ms(advance);dt.append(t);ranks.append(rank);ref=replay(K,Y,A,B,ref);errs.append(float(np.linalg.norm(st-ref))); assert errs[-1]<=E+1e-9 and E<=.1+1e-12
                result['router'].append(dict(seed=seed,kind=kind,method=name,latencies_ms=dt,ranks=ranks,errors=errs))
    print(json.dumps(result,allow_nan=False))
if __name__=='__main__':main()
