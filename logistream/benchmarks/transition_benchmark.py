"""Exploratory single-thread CPU timings; separate from deterministic results."""
import json,platform,time,statistics
import numpy as np
from logistream.core.transition_core import Tree,Checkpoints,ReducedCheckpoints,replay
from logistream.experiments.transition_experiment import edit_stream,B

def bench():
    out=[]
    for seed in range(3200,3205):
        U,k,y,a,b,s,edits=edit_stream(seed)
        # Same immutable initial input per method; rotate method order.
        methods=['replay','checkpoint','reduced_checkpoint','dense_tree','subspace_tree']; rot=seed%len(methods)
        for method in methods[rot:]+methods[:rot]:
            kk,yy,aa,bb=[x.copy() for x in (k,y,a,b)]
            t=time.perf_counter_ns()
            if method=='checkpoint': obj=Checkpoints(kk,yy,aa,bb,B,s)
            elif method=='reduced_checkpoint': obj=ReducedCheckpoints(kk,yy,aa,bb,B,s,U)
            elif method=='dense_tree': obj=Tree(kk,yy,aa,bb,B)
            elif method=='subspace_tree': obj=Tree(kk,yy,aa,bb,B,U)
            else: obj=None; initial=replay(kk,yy,aa,bb,s)
            init=(time.perf_counter_ns()-t)/1e6
            for band,i,key,val,alpha,beta in edits:
                start=time.perf_counter_ns()
                if obj is None:
                    kk[i]=key; yy[i]=val; aa[i]=alpha; bb[i]=beta
                    res=replay(kk,yy,aa,bb,s)
                else:
                    obj.replace(i,key,val,alpha,beta)
                    res=obj.final(s) if isinstance(obj,Tree) else obj.final()
                ms=(time.perf_counter_ns()-start)/1e6
                out.append(dict(seed=seed,method=method,band=band,edit_index=i,ms=ms,build_ms=init))
                if obj is not None:
                    kk[i]=key; yy[i]=val; aa[i]=alpha; bb[i]=beta
                    assert np.linalg.norm(res-replay(kk,yy,aa,bb,s))<1e-10
    return dict(environment=dict(python=platform.python_version(),numpy=np.__version__,processor=platform.processor()),rows=out)
if __name__=='__main__': print(json.dumps(bench(),indent=2))
