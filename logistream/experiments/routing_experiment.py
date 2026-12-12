"""Independent-episode calibration of selective routing; synthetic mechanism experiment.
No test labels enter the policy. Cost is an analytic dense ridge-work proxy, not FLOPs/time.
"""
import json, math, platform, sys
from itertools import product
import numpy as np

LEVELS=(4,4,8,2); V=8; NTRAIN=64; NVAL=32
T=np.array(list(product(*(range(n) for n in LEVELS))))
MODES=('add','schema','other','wide')
PAIRS={'add':(), 'schema':((0,1),(2,3)), 'other':((0,2),), 'wide':tuple((a,b) for a in range(4) for b in range(a+1,4))}

def features(mode):
    blocks=[np.eye(n)[T[:,j]] for j,n in enumerate(LEVELS)]
    for a,b in PAIRS[mode]:
        blocks.append(np.eye(LEVELS[a]*LEVELS[b])[T[:,a]*LEVELS[b]+T[:,b]])
    return np.concatenate(blocks,axis=1)
X={m:features(m) for m in MODES}
D={m:x.shape[1] for m,x in X.items()}
# Count dense matrix product and solve work in multiply-like units; no hardware claim.
C={m:NTRAIN*d*d+NTRAIN*d*V+d*d*V+d**3/3+NVAL*d*V for m,d in D.items()}
# Policy configurations are fixed before simulation; one queried tuple per independent episode.
THRESHOLDS=(.02,.05,.1,.2,.4,.6,1.,2.,float('inf'))
FAMILIES=(*MODES,'select','cascade_005','cascade_02')
CONFIGS=tuple((f,t) for f in FAMILIES for t in THRESHOLDS)
ALPHA=.05; RISK=.10; N_CAL=1200; N_TEST=1600; N_SHIFT=1600
REGIMES=('additive','schema_pair','other_pair','random','triple')
IID=(.40,.30,.20,.10,0.); SHIFT=(.20,.15,.10,.25,.30)

def fit_scores(tr, va, y):
    """Fits use support labels only; validation labels are disjoint from the query."""
    out={}
    for m,x in X.items():
        a=x[tr]; w=np.linalg.solve(a.T@a+.01*np.eye(D[m]),a.T@y[tr]); p=x[va]@w
        e=float(np.sum((p-y[va])**2)/max(np.sum(y[va]**2),1e-12))
        out[m]=(e,w)
    return out

def route(scores,f):
    if f in MODES: tried=(f,)
    elif f=='select': tried=MODES
    elif f.startswith('cascade_'):
        early={'cascade_005':.05,'cascade_02':.2}[f]
        tried=[]
        for m in MODES:
            tried.append(m)
            if scores[m][0]<=early: break
    else: raise ValueError(f)
    chosen=min(tried,key=lambda m:scores[m][0]); return chosen, sum(C[m] for m in tried)

def generate(seed, probs):
    rng=np.random.default_rng(seed); regime=rng.choice(REGIMES,p=probs)
    add=sum(rng.normal(size=(n,V))[T[:,j]] for j,n in enumerate(LEVELS))/2
    if regime=='additive': y=add
    elif regime=='schema_pair': y=(add+(rng.normal(size=(4,4,V))[T[:,0],T[:,1]]+rng.normal(size=(8,2,V))[T[:,2],T[:,3]])/np.sqrt(2))/np.sqrt(2)
    elif regime=='other_pair': y=(add+rng.normal(size=(4,8,V))[T[:,0],T[:,2]])/np.sqrt(2)
    elif regime=='triple': y=(add+rng.normal(size=(4,4,8,V))[T[:,0],T[:,1],T[:,2]])/np.sqrt(2)
    else: y=rng.normal(size=(len(T),V))
    # Small independent label noise, including on query; no noiseless oracle assumption.
    y+=.05*rng.normal(size=y.shape)
    order=rng.permutation(len(T)); tr=order[:NTRAIN]; va=order[NTRAIN:NTRAIN+NVAL]; q=order[NTRAIN+NVAL]
    return str(regime),tr,va,int(q),y

def episode(seed, probs):
    regime,tr,va,q,y=generate(seed,probs)
    scores=fit_scores(tr,va,y); truth=int(y[q].argmax()); routes={}
    for f in FAMILIES:
        m,c=route(scores,f); loss=int(int((X[m][q]@scores[m][1]).argmax())!=truth)
        routes[f]=dict(mode=m,score=scores[m][0],error=loss,cost=c+D[m]*V,fit_cost=c)
    return dict(seed=seed,regime=str(regime),routes=routes)

def upper(k,n,alpha):
    """One-sided Clopper-Pearson upper bound, via binomial CDF inversion."""
    if not 0<=k<=n or not 0<alpha<1: raise ValueError('binomial inputs')
    if n==0 or k==n: return 1.
    if k==0: return -math.expm1(math.log(alpha)/n)
    j=np.arange(k+1,dtype=float); logc=np.array([math.lgamma(n+1)-math.lgamma(i+1)-math.lgamma(n-i+1) for i in range(k+1)])
    lo,hi=k/n,1.
    for _ in range(50):
        p=(lo+hi)/2
        z=logc+j*math.log(p)+(n-j)*math.log1p(-p); mx=float(z.max())
        cdf=mx+math.log(float(np.exp(z-mx).sum()))
        if cdf>math.log(alpha): lo=p
        else: hi=p
    return hi

def evaluate(rows,f,t):
    accepted=[r['routes'][f] for r in rows if r['routes'][f]['score']<=t]
    n=len(accepted); k=sum(r['error'] for r in accepted)
    costs=[r['routes'][f]['cost'] if r['routes'][f]['score']<=t else r['routes'][f]['fit_cost'] for r in rows]
    return dict(total=len(rows),accepted=n,errors=k,coverage=n/len(rows),risk=k/n if n else None,correct_fraction=(n-k)/len(rows),mean_work=float(np.mean(costs)),chosen={m:sum(r['mode']==m for r in accepted) for m in MODES})

def main():
    splits={s:[episode(seed+i,p) for i in range(n)] for s,seed,n,p in [('cal',310000,N_CAL,IID),('test',410000,N_TEST,IID),('shift',510000,N_SHIFT,SHIFT)]}
    rows=[]
    for f,t in CONFIGS:
        a=evaluate(splits['cal'],f,t); u=upper(a['errors'],a['accepted'],ALPHA/len(CONFIGS))
        rows.append(dict(family=f,threshold=t if math.isfinite(t) else 'inf',cal=a,upper=u,certified=u<=RISK))
    eligible=[r for r in rows if r['certified']]
    # Maximize coverage then minimize work; a second predeclared cost-constrained selector.
    # Both selectors draw from the same simultaneous confidence family.
    def pick(rs): return max(rs,key=lambda r:(r['cal']['coverage'],-r['cal']['mean_work'])) if rs else None
    cap=C['wide']+D['wide']*V
    choices={'max_coverage':pick(eligible),'under_wide_work':pick([r for r in eligible if r['cal']['mean_work']<=cap])}
    for f in FAMILIES: choices[f]=pick([r for r in eligible if r['family']==f])
    def report(r):
        if r is None: return None
        f=r['family']; t=float(r['threshold']); return dict(**r,test=evaluate(splits['test'],f,t),shift=evaluate(splits['shift'],f,t),test_by_regime={g:evaluate([x for x in splits['test'] if x['regime']==g],f,t) for g in REGIMES if any(x['regime']==g for x in splits['test'])})
    unselective={f:{s:evaluate(split,f,float('inf')) for s,split in splits.items()} for f in FAMILIES}
    print(json.dumps(dict(environment=dict(python=sys.version.split()[0],numpy=np.__version__,platform=platform.platform()),config=dict(levels=LEVELS,dimensions=D,work=C,calibration=N_CAL,test=N_TEST,shift=N_SHIFT,iid=IID,shift_mix=SHIFT,regimes=REGIMES,alpha=ALPHA,risk=RISK,candidates=len(CONFIGS),work_cap=cap),calibration_grid=rows,selected={k:report(r) for k,r in choices.items()},unselective=unselective,episodes=splits),indent=2,allow_nan=False))
if __name__=='__main__': main()
