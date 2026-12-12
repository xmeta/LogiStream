"""LogiStream v0.1: CPU-only synthetic mechanism checks, no training.
Run: python experiment.py > results.json  (requires numpy)
"""
import json, sys, platform
import numpy as np

D, V, R = 128, 16, 4
SEEDS = list(range(20))
def unit(rng, n, d):
    a = rng.normal(size=(n,d)); return a/np.linalg.norm(a,axis=1,keepdims=True)

def data(seed, n, skew):
    rng=np.random.default_rng(seed)
    counts=[3*n//4]+[(n-3*n//4)//3]*3 if skew else [n//4]*4
    counts[-1]+=n-sum(counts)
    pairs=np.array([(r,e) for r,c in enumerate(counts) for e in range(c)])
    pairs=pairs[rng.permutation(n)]
    roles, entities=pairs.T
    values=unit(rng,n,V)
    dense=unit(rng,n,D)
    blind=unit(rng,max(counts),D)[entities]
    banks=unit(rng,n,D//R)
    return roles, values, dense, blind, banks

def readout(roles, values, keys, banked):
    S=np.zeros((R if banked else 1,V,keys.shape[1]))
    for r,v,k in zip(roles, values,keys):
        s=S[r if banked else 0]; s += np.outer(v-s@k,k)
    y=np.array([S[r if banked else 0]@k for r,k in zip(roles,keys)])
    err=np.mean(np.sum((y-values)**2,axis=1))
    acc=np.mean(np.argmax(y@values.T,axis=1)==np.arange(len(values)))
    assert S.size==D*V
    return [float(err),float(acc)]

def main():
    rows=[]
    for skew in [False,True]:
        for n in [16,32,64,128,256]:
            obs={m:[] for m in ['entity_only','dense_composite','role_banks']}
            for seed in SEEDS:
                r,v,k,b,p=data(seed,n,skew)
                for mode,keys,banked in [('entity_only',b,False),('dense_composite',k,False),('role_banks',p,True)]:
                    obs[mode].append(readout(r,v,keys,banked))
            a=np.array(obs['role_banks']); b=np.array(obs['dense_composite']); diff=a-b
            # paired bootstrap over seed-level accuracy and squared error; descriptive only
            rng=np.random.default_rng(20261212)
            boot=diff[rng.integers(0,len(SEEDS),(10000,len(SEEDS)))].mean(axis=1)
            rows.append({'distribution':'skew' if skew else 'balanced','facts':n,'seed_observations':obs,
                         'methods':{m:{'mean_squared_l2':float(np.mean(x,axis=0)[0]),'accuracy':float(np.mean(x,axis=0)[1]),'seed_sd_accuracy':float(np.std(x,axis=0,ddof=1)[1])} for m,x in obs.items()},
                         'paired_bank_minus_dense':{'mean_squared_l2':float(diff.mean(axis=0)[0]),'accuracy':float(diff.mean(axis=0)[1]),'bootstrap_95_accuracy':np.quantile(boot[:,1],[.025,.975]).tolist()}})
    # Exact isolation in a single update; and conditional nonexpansion
    rng=np.random.default_rng(42); k=unit(rng,1,32)[0]; s=rng.normal(size=(4,16,32)); old=s.copy(); v=unit(rng,1,16)[0]; s[2]+=np.outer(v-s[2]@k,k)
    assert np.array_equal(s[[0,1,3]],old[[0,1,3]])
    max_excess=-np.inf
    for _ in range(1000):
        k=unit(rng,1,16)[0]; alpha=rng.uniform(.01,1); beta=rng.uniform(0,2*alpha); A=alpha*np.eye(16)-beta*np.outer(k,k); E=rng.normal(size=(8,16));
        excess=np.linalg.norm(E@A,'fro')-alpha*np.linalg.norm(E,'fro'); max_excess=max(max_excess,excess); assert excess<1e-12
    print(json.dumps({'environment':{'python':sys.version.split()[0],'numpy':np.__version__,'platform':platform.platform()},'state_elements':D*V,'dtype':'float64','seeds':SEEDS,'alpha':1,'beta':1,'checks':{'bank_isolation':True,'nonexpansion_1000':True,'max_nonexpansion_excess':max_excess},'rows':rows},indent=2))
if __name__=='__main__': main()
