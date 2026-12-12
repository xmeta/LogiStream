"""Controlled synthetic binding: no training, no language-model benchmark.
Run with OPENBLAS_NUM_THREADS=1. All seed-level observations are saved.
"""
import hashlib, json, platform, sys
from itertools import product
import numpy as np
from logistream.experiments.experiment import data, unit
D,V=128,16
SEEDS=list(range(20))

def bits(seed, tag, obj, d=D):
    key=json.dumps([seed,tag,obj],separators=(',',':')).encode()
    raw=hashlib.shake_256(key).digest((d+7)//8)
    return (2*np.unpackbits(np.frombuffer(raw,dtype=np.uint8))[:d].astype(float)-1)/np.sqrt(d)

def keys(seed, tuples, mode):
    if mode=='hash': return np.array([bits(seed,'tuple',t) for t in tuples])
    if mode=='binding':
        return np.array([np.prod([bits(seed,'field'+str(i),x)*np.sqrt(D) for i,x in enumerate(t)],axis=0)/np.sqrt(D) for t in tuples])
    if mode=='concat': return np.array([np.concatenate([bits(seed,'field'+str(i),x,D//4) for i,x in enumerate(t)])/2 for t in tuples])
    if mode=='entity': return np.array([bits(seed,'entity',t[2]) for t in tuples])
    raise ValueError(mode)

def update(K,Y,kind='delta',alpha=1.,beta=1.,passes=1):
    S=np.zeros((V,D))
    if kind=='ls': return Y.T@np.linalg.pinv(K.T)
    if kind=='rls':
        # Ridge lambda=1e-2, P tracks inverse regularized covariance; FP64.
        P=np.eye(D)*100
        for k,v in zip(K,Y):
            u=P@k; g=u/(1+k@u)
            S+=np.outer(v-S@k,g); P-=np.outer(g,u)
        return S
    for _ in range(passes):
        for k,v in zip(K,Y):
            if kind=='gdn': S*=alpha; S+=beta*np.outer(v-S@k,k)
            else: S=alpha*S+beta*np.outer(v-S@k,k)
    return S

def score(S,K,Y):
    out=K@S.T
    return {'accuracy':float(np.mean(np.argmax(out@Y.T,axis=1)==np.arange(len(Y)))), 'mse_l2':float(np.mean(np.sum((out-Y)**2,axis=1)))}

def main():
    rows=[]; agg=[]
    # Full factorial components; sample distinct tuples without replacement.
    # No learning: write every evaluated tuple before querying; no predictive generalization claim.
    universe=list(product(range(4),range(4),range(16),range(2)))
    for n in (64,128,256):
        for distribution in ('uniform','skew_role'):
            records=[]
            for seed in SEEDS:
                rng=np.random.default_rng(seed+1000)
                pool0=[t for t in universe if t[1]==0]; pool1=[t for t in universe if t[1]!=0]
                if distribution=='uniform': ts=[universe[i] for i in rng.choice(len(universe),n,replace=False)]
                else:
                    # 75% concentration where feasible; role-0 pool=128. 256 uses 50%.
                    m=min(3*n//4,len(pool0)); ts=[pool0[i] for i in rng.choice(len(pool0),m,replace=False)]+[pool1[i] for i in rng.choice(len(pool1),n-m,replace=False)]
                    ts=[ts[i] for i in rng.permutation(n)]
                Y=unit(rng,n,V)
                for mode in ('hash','binding','concat','entity'):
                    K=keys(seed,ts,mode); read=keys(seed,ts,mode)
                    assert np.array_equal(K,read)
                    for method in ('delta','delta4','ls','rls') if mode in ('hash','binding') else ('delta',):
                        S=update(K,Y,'delta' if method=='delta4' else method,passes=4 if method=='delta4' else 1)
                        records.append({'seed':seed,'key':mode,'update':method,**score(S,read,Y)})
            rows.append({'n':n,'distribution':distribution,'role0_fraction_target':None if distribution=='uniform' else min(3*n//4,128)/n,'observations':records})
            for mode,method in sorted({(r['key'],r['update']) for r in records}):
                vals=[r for r in records if r['key']==mode and r['update']==method]; a=np.array([r['accuracy'] for r in vals]); mse=np.array([r['mse_l2'] for r in vals]); base=np.array([r['accuracy'] for r in records if r['key']=='hash' and r['update']=='delta']); diff=a-base
                boot=diff[np.random.default_rng(777).integers(0,len(SEEDS),(10000,len(SEEDS)))].mean(1)
                agg.append({'n':n,'distribution':distribution,'key':mode,'update':method,'accuracy':float(a.mean()),'sd_accuracy':float(a.std(ddof=1)),'mse_l2':float(mse.mean()),'paired_vs_hash_delta_ci95':np.quantile(boot,[.025,.975]).tolist()})
    # Match original random-key setting, add ideal batch reference.
    legacy=[]
    for n in (64,128,256):
        for seed in SEEDS:
            r,y,k,b,p=data(seed,n,False)
            for method in ('delta','ls'):
                legacy.append({'n':n,'seed':seed,'update':method,**score(update(k,y,method),k,y)})
    gates=[]
    for seed in SEEDS:
        rng=np.random.default_rng(seed); K=unit(rng,64,D); Y=unit(rng,64,V)
        for alpha,beta in ((1.,1.),(.99,.5),(.95,.5),(.5,1.)):
            for kind in ('delta','gdn'):
                gates.append({'seed':seed,'alpha':alpha,'beta':beta,'update':kind,**score(update(K,Y,kind,alpha,beta),K,Y)})
    # RLS versus independent batch ridge, and nonexpansion does not imply bounded state.
    rng=np.random.default_rng(555); K=unit(rng,80,D); Y=unit(rng,80,V)
    rls=update(K,Y,'rls'); ridge=np.linalg.solve(K.T@K+.01*np.eye(D),K.T@Y).T
    err=float(np.max(np.abs(rls-ridge))); assert err<1e-9
    s=np.zeros(2)
    for i in range(1000):
        k=np.array([1.,0.]) if i==0 else np.array([-s[1],s[0]])/np.linalg.norm(s)
        s+= (1-s@k)*k
    norm=float(np.linalg.norm(s)); assert abs(norm-np.sqrt(1000))<1e-9
    # Rectangle identity: pairwise decorrelation is not mutual independence.
    A=keys(0,[(0,0,0,0),(0,0,1,0),(0,1,0,0),(0,1,1,0)],'binding')
    assert np.array_equal(np.prod(A*np.sqrt(D),axis=0),np.ones(D))
    print(json.dumps({'environment':{'python':sys.version.split()[0],'numpy':np.__version__,'platform':platform.platform()},'state_elements':D*V,'rls_extra_elements':D*D,'seeds':SEEDS,'summary':agg,'rows':rows,'random_key_reference':legacy,'gate_comparison':gates,'checks':{'rls_vs_ridge_max_abs':err,'unbounded_norm_1000':norm,'rectangle_identity':True}},indent=2))
if __name__=='__main__': main()
