"""Follow-up to routing pilot: locked thresholds, fresh calibration and tests.
No choices based on follow-up test outcomes. Budget is deliberately just enough for three fits.
"""
import json, platform, sys
import numpy as np
from logistream.experiments.routing_experiment import generate, IID, SHIFT, C, D, V, upper
from logistream.core.budget_router import BudgetRouter
BUDGET=sum(C[m] for m in ('add','schema','other'))+max(D.values())*V

def run(seed,n,probs,shift_label=False):
    router=BudgetRouter(BUDGET); rows=[]
    for i in range(n):
        regime,tr,va,q,y=generate(seed+i,probs)
        r=router.predict(tr,va,q,y[tr],y[va]); truth=int(y[q].argmax())
        # Explicit conditional shift: query label coding changes, support remains unchanged.
        if shift_label: truth=(truth+1)%V
        assert r['work']<=BUDGET
        rows.append(dict(seed=seed+i,regime=regime,truth=truth,**r))
    accepted=[r for r in rows if r['status']=='CANDIDATE']; k=sum(r['prediction']!=r['truth'] for r in accepted)
    return dict(total=n,accepted=len(accepted),errors=k,coverage=len(accepted)/n,risk=k/len(accepted) if accepted else None,mean_work=float(np.mean([r['work'] for r in rows])),max_work=max(r['work'] for r in rows),modes={m:sum(r['mode']==m for r in accepted) for m in D},rows=rows)

def main():
    results={s:run(seed,n,p,flip) for s,seed,n,p,flip in [('cal',610000,1200,IID,False),('test',710000,1600,IID,False),('shift',810000,1600,SHIFT,False),('label_shift',910000,1600,IID,True)]}
    a=results['cal']; u=upper(a['errors'],a['accepted'],.05)
    print(json.dumps(dict(environment=dict(python=sys.version.split()[0],numpy=np.__version__,platform=platform.platform()),budget=BUDGET,early=.2,accept=.1,upper=u,certified=u<=.1,results=results),indent=2,allow_nan=False))
if __name__=='__main__': main()
