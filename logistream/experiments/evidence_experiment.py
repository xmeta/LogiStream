"""Observed-group calibration and label-budgeted recertification, synthetic episodes."""
import json, platform, sys
import numpy as np
from logistream.experiments.routing_experiment import generate, IID, SHIFT, X, D, C, V, upper
from logistream.experiments.budget_experiment import BUDGET
from logistream.core.budget_router import validated_split, finite_score
G=('add','schema','other'); T=(.02,.05,.1,.2,.4,.6,1.,2.,None)
ALPHA=.05; RISK=.1; QUOTAS=(30,100,300)
SPLITS={'cal':(1100000,6000,IID),'audit':(2200000,4000,IID),'test':(2300000,4000,IID),'mix_pool':(2400000,6000,IID),'within_audit':(2500000,4000,SHIFT),'within_test':(2600000,4000,SHIFT)}
RETENTION={'add':.03,'schema':.05,'other':1.}
def trace(tr,va,q,ytr,yva):
    tr,va,q,ytr,yva=validated_split(tr,va,q,ytr,yva)
    spent=0.; best=None; tried=[]
    for m in G:
        if spent+C[m]+max(D.values())*V>BUDGET: break
        a=X[m][tr]; w=np.linalg.solve(a.T@a+.01*np.eye(D[m]),a.T@ytr)
        pred=X[m][va]@w; score=finite_score(pred,yva); spent+=C[m]; tried.append(m)
        if not np.isfinite(w).all() or not np.isfinite(pred).all() or score is None: raise ValueError('nonfinite evidence fit')
        if best is None or score<best[0]: best=(score,m,w)
        if score<=.2: break
    score,m,w=best; read=D[m]*V
    assert spent+read<=BUDGET
    pred=X[m][q]@w
    if not np.isfinite(pred).all(): raise ValueError('nonfinite evidence prediction')
    return dict(group=m,score=score,prediction=int(pred.argmax()),fit_work=spent,read_work=read,tried=tried)
def episode(seed,probs):
    regime,tr,va,q,y=generate(seed,probs)
    return dict(seed=seed,regime=regime,truth=int(y[q].argmax()),**trace(tr,va,q,y[tr],y[va]))
def accepts(r,p):
    return r['group'] in p and (p[r['group']] is None or r['score']<=p[r['group']])
def error(r): return r['prediction']!=r['truth']
def metric(rows,p):
    a=[r for r in rows if accepts(r,p)]; k=sum(error(r) for r in a); n=len(a)
    return dict(total=len(rows),accepted=n,errors=k,coverage=n/len(rows) if rows else None,risk=k/n if n else None,correct_fraction=(n-k)/len(rows) if rows else None,mean_work=sum(r['fit_work']+r['read_work'] for r in rows)/len(rows) if rows else None)
def assess(rows,p): return dict(overall=metric(rows,p),groups={g:metric([r for r in rows if r['group']==g],p) for g in G})
def calibrate(rows):
    a=ALPHA/((len(G)+1)*len(T)); grid={}
    for g in ('pooled',*G):
        data=rows if g=='pooled' else [r for r in rows if r['group']==g]; grid[g]=[]
        for t in T:
            m=metric(data,{h:t for h in G} if g=='pooled' else {g:t}); u=upper(m['errors'],m['accepted'],a)
            grid[g].append(dict(threshold=t,upper=u,certified=u<=RISK,**m))
    chosen={g:max((x for x in grid[g] if x['certified']),key=lambda x:x['accepted'],default=None) for g in grid}
    return dict(grid=grid,chosen=chosen,pooled={g:chosen['pooled']['threshold'] for g in G} if chosen['pooled'] else {},group={g:chosen[g]['threshold'] for g in G if chosen[g] is not None},alpha_per_test=a)
def shifted(rows,group='schema'):
    return [dict(r,truth=(r['truth']+1)%V) if r['group']==group else dict(r) for r in rows]
def partial_shift(rows,group='schema',prob=.10,seed=2800000):
    rng=np.random.default_rng(seed)
    return [dict(r,truth=(r['truth']+1)%V) if r['group']==group and u<prob else dict(r) for r,u in zip(rows,rng.random(len(rows)))]
def collect(rows,p,q,mode):
    if q<0 or mode not in ('balanced','stream'): raise ValueError('audit budget')
    chosen={g:[] for g in G}; used=0
    for r in rows:
        if not accepts(r,p): continue
        g=r['group']
        if mode=='balanced' and len(chosen[g])>=q: continue
        if used>=q*len(p): break
        chosen[g].append(r); used+=1
    return chosen
def audit(rows,p,q,mode,a):
    chosen=collect(rows,p,q,mode); report={}; alarm_gate={}; cert_gate={}
    for g in G:
        z=chosen[g]; n=len(z); k=sum(error(r) for r in z); lo=1-upper(n-k,n,a); hi=upper(k,n,a)
        alarm=n>0 and lo>RISK; certified=n>0 and hi<=RISK
        if g in p and not alarm: alarm_gate[g]=p[g]
        if g in p and certified: cert_gate[g]=p[g]
        report[g]=dict(n=n,k=k,lower=lo,upper=hi,alarm=alarm,certified=certified,seeds=[r['seed'] for r in z])
    return dict(quota=q,mode=mode,labels=sum(len(z) for z in chosen.values()),label_budget=q*len(p),groups=report,alarm_gate=alarm_gate,cert_gate=cert_gate)
def main():
    data={s:[episode(seed+i,p) for i in range(n)] for s,(seed,n,p) in SPLITS.items()}
    cal=calibrate(data['cal']); p=cal['group']; pool=cal['pooled']
    rng=np.random.default_rng(2700000); mix=[r for r,u in zip(data['mix_pool'],rng.random(len(data['mix_pool']))) if u<RETENTION[r['group']]]
    conditions={'iid':(data['audit'],data['test']),'conditional_label_change':(shifted(data['audit']),shifted(data['test'])),'moderate_label_change':(partial_shift(data['audit']),partial_shift(data['test'],seed=2900000)),'within_group_change':(data['within_audit'],data['within_test'])}
    a=ALPHA/(2*len(G)*len(QUOTAS)*2*len(conditions)); reports={}
    for s,(ar,te) in conditions.items():
        report=dict(pooled=assess(te,pool),group=assess(te,p),audit=[])
        for q in QUOTAS:
            for m in ('balanced','stream'):
                res=audit(ar,p,q,m,a); res['alarm_test']=assess(te,res['alarm_gate']); res['cert_test']=assess(te,res['cert_gate']); report['audit'].append(res)
        reports[s]=report
    reports['group_mix']=dict(pooled=assess(mix,pool),group=assess(mix,p),retained=len(mix),seeds=[r['seed'] for r in mix])
    print(json.dumps(dict(environment=dict(python=sys.version.split()[0],numpy=np.__version__,platform=platform.platform()),config=dict(groups=G,thresholds=T,alpha=ALPHA,risk=RISK,budget=BUDGET,quotas=QUOTAS,audit_alpha_per_tail=a,retention=RETENTION,splits=SPLITS,shift_group="schema",moderate_probability=.10,moderate_seeds=[2800000,2900000],mix_seed=2700000),calibration=cal,reports=reports,episodes=data),indent=2,allow_nan=False))
if __name__=='__main__': main()
