"""Held-out combinations: learned linear value maps, no test writes or test fitting.
Synthetic targets deliberately include matching and mismatched structural priors.
"""
import json, platform, sys
from itertools import product
import numpy as np
from logistream.experiments.structured_experiment import keys, bits
D,V=128,16
SEEDS=range(20)
LEVELS=(4,4,16,2)
T=np.array(list(product(*(range(n) for n in LEVELS))))

def features(seed, mode):
    ts=[tuple(map(int,t)) for t in T]
    if mode in ('hash','binding','concat'): return keys(seed,ts,mode)
    X=np.zeros((len(T),D)); i=np.arange(len(T)); off=0
    for j,n in enumerate(LEVELS):
        X[i,off+T[:,j]]=1; off+=n
    if mode=='schema_pairs':
        for a,b in ((0,1),(2,3)):
            X[i,off+T[:,a]*LEVELS[b]+T[:,b]]=1; off+=LEVELS[a]*LEVELS[b]
    elif mode=='all_pairs_hash':
        # Signed random projection of the six pair blocks into remaining 102 coordinates.
        for a in range(4):
            for b in range(a+1,4):
                X[:,off:]+=np.array([bits(seed,f'pair{a}:{b}',[t[a],t[b]],D-off) for t in ts])
    elif mode!='additive': raise ValueError(mode)
    return X/np.linalg.norm(X,axis=1,keepdims=True)

def ridge(X,Y):
    return np.linalg.solve(X.T@X+.01*np.eye(D),X.T@Y)

def main():
    rows=[]
    for seed in SEEDS:
        rng=np.random.default_rng(12000+seed); order=rng.permutation(len(T)); tr,te=order[:256],order[256:]
        assert not set(tr)&set(te)
        assert all(set(T[tr,j])==set(range(n)) for j,n in enumerate(LEVELS))
        add=sum(rng.normal(size=(n,V))[T[:,j]] for j,n in enumerate(LEVELS))/2
        pair=(rng.normal(size=(4,4,V))[T[:,0],T[:,1]]+rng.normal(size=(16,2,V))[T[:,2],T[:,3]])/np.sqrt(2)
        other=rng.normal(size=(4,16,V))[T[:,0],T[:,2]]
        noise=rng.normal(size=(len(T),V))
        Xs={m:features(seed,m) for m in ('hash','binding','concat','additive','schema_pairs','all_pairs_hash')}
        for regime,Y in [('additive',add),('schema_pair',(add+pair)/np.sqrt(2)),('other_pair',(add+other)/np.sqrt(2)),('random',noise)]:
            for mode in (*Xs,'zero','mean'):
                if mode in Xs:
                    X=Xs[mode]; W=ridge(X[tr],Y[tr]); pred=X[te]@W; train=X[tr]@W
                else:
                    v=np.zeros(V) if mode=='zero' else Y[tr].mean(0)
                    pred=np.broadcast_to(v,Y[te].shape); train=np.broadcast_to(v,Y[tr].shape)
                rows.append(dict(seed=seed,regime=regime,mode=mode,n_train=len(tr),n_test=len(te),nmse=float(np.sum((pred-Y[te])**2)/np.sum(Y[te]**2)),accuracy=float(np.mean(pred.argmax(1)==Y[te].argmax(1))),train_nmse=float(np.sum((train-Y[tr])**2)/np.sum(Y[tr]**2))))
    summary=[]; idx=np.random.default_rng(444).integers(0,len(SEEDS),(10000,len(SEEDS)))
    for regime in sorted({r['regime'] for r in rows}):
        base=np.array([r['nmse'] for r in rows if r['regime']==regime and r['mode']=='hash'])
        for mode in sorted({r['mode'] for r in rows}):
            rs=[r for r in rows if r['regime']==regime and r['mode']==mode]; a=np.array([r['nmse'] for r in rs]); d=a-base
            summary.append(dict(regime=regime,mode=mode,nmse=float(a.mean()),accuracy=float(np.mean([r['accuracy'] for r in rs])),delta_nmse_ci95=np.quantile(d[idx].mean(1),[.025,.975]).tolist()))
    print(json.dumps(dict(environment=dict(python=sys.version.split()[0],numpy=np.__version__,platform=platform.platform()),state_elements=D*V,rows=rows,summary=summary),indent=2))
if __name__=='__main__': main()
