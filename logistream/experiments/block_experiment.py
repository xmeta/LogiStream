"""Single-pass regularized block projection, comparisons with exact and iterative fits."""
import json, sys, platform
import numpy as np
from logistream.experiments.experiment import unit
from logistream.experiments.structured_experiment import update,score
D,V=128,16

def block(K,Y,b,lam=.01):
    S=np.zeros((V,D))
    for i in range(0,len(K),b):
        X=K[i:i+b]; R=Y[i:i+b]-X@S.T
        S+=np.linalg.solve(X@X.T+lam*np.eye(len(X)),R).T@X
    return S

def main():
    rows=[]
    for seed in range(20):
        for n in (64,128,256):
            rng=np.random.default_rng(20000+seed); K0=unit(rng,n,D); Y=unit(rng,n,V)
            for regime in ('independent','correlated'):
                if regime=='independent': K=K0
                else:
                    centers=unit(rng,8,D); K=K0*.35+centers[np.arange(n)%8]; K/=np.linalg.norm(K,axis=1,keepdims=True)
                methods={f'block{b}':block(K,Y,b) for b in (1,4,16,32)}
                methods.update(delta=update(K,Y),delta4=update(K,Y,passes=4),rls=update(K,Y,'rls'),ls=update(K,Y,'ls'))
                for method,S in methods.items(): rows.append(dict(seed=seed,n=n,regime=regime,method=method,**score(S,K,Y)))
    # Independent KKT residual and scalar delta equivalence.
    rng=np.random.default_rng(13); K=unit(rng,16,D); Y=unit(rng,16,V); lam=.01
    S=block(K,Y,16,lam); ref=np.linalg.solve(K.T@K+lam*np.eye(D),K.T@Y).T
    err=float(np.max(np.abs(S-ref))); assert err<1e-9
    scalar=float(np.max(np.abs(block(K,Y,1,0)-update(K,Y)))); assert scalar<1e-12
    summary=[]
    for n in (64,128,256):
        for regime in ('independent','correlated'):
            for method in sorted({r['method'] for r in rows}):
                rs=[r for r in rows if (r['n'],r['regime'],r['method'])==(n,regime,method)]
                summary.append(dict(n=n,regime=regime,method=method,accuracy=float(np.mean([r['accuracy'] for r in rs])),mse_l2=float(np.mean([r['mse_l2'] for r in rs]))))
    print(json.dumps(dict(environment=dict(python=sys.version.split()[0],numpy=np.__version__,platform=platform.platform()),state_elements=D*V,rows=rows,summary=summary,checks=dict(batch_ridge_max_abs=err,scalar_delta_max_abs=scalar)),indent=2))
if __name__=='__main__': main()
