"""Lazy, hard-work-budget selective candidate router; no query label parameter.
Work is the declared proxy, not a bound on time or memory.
"""
import numpy as np
from logistream.experiments.routing_experiment import X,D,C,V,MODES

class BudgetRouter:
    def __init__(self,budget,early=.2,accept=.1):
        if not np.isfinite(budget) or budget<0: raise ValueError('budget')
        # Positive infinity is the explicit unfiltered finite-score reference mode.
        # Nonfinite scores/predictions still fail closed independently of thresholds.
        if not np.isfinite(early) or early<0 or np.isnan(accept) or accept<0:
            raise ValueError('threshold')
        self.budget=budget; self.early=early; self.accept=accept
    def predict(self,tr,va,q,ytr,yva):
        tr,va=np.asarray(tr),np.asarray(va)
        if tr.ndim!=1 or va.ndim!=1 or not np.issubdtype(tr.dtype,np.integer) or not np.issubdtype(va.dtype,np.integer) or not isinstance(q,(int,np.integer)) or isinstance(q,(bool,np.bool_)):
            raise ValueError('indices')
        n=len(X[MODES[0]])
        if not (0<=q<n and np.all((tr>=0)&(tr<n)) and np.all((va>=0)&(va<n))): raise ValueError('index range')
        if len(set(tr))!=len(tr) or len(set(va))!=len(va) or set(tr)&set(va) or q in set(tr)|set(va): raise ValueError('split overlap')
        if len(tr)!=64 or len(va)!=32 or ytr.shape!=(64,V) or yva.shape!=(32,V): raise ValueError('shape')
        if not all(np.isrealobj(x) and np.isfinite(x).all() for x in (ytr,yva)): raise ValueError('labels')
        spent=0.; best=None; tried=[]
        for m in MODES:
            # Reserve one read at maximum expert width before initiating a fit.
            if spent+C[m]+max(D.values())*V>self.budget: break
            a=X[m][tr]; w=np.linalg.solve(a.T@a+.01*np.eye(D[m]),a.T@ytr); p=X[m][va]@w
            spent+=C[m]; tried.append(m)
            score=float(np.sum((p-yva)**2)/max(np.sum(yva**2),1e-12))
            if not np.isfinite(w).all() or not np.isfinite(p).all() or not np.isfinite(score):
                return dict(status='UNKNOWN',prediction=None,work=spent,tried=tried,mode=None)
            if best is None or score<best[0]: best=(score,m,w)
            if score<=self.early: break
        if best is None or best[0]>self.accept: return dict(status='UNKNOWN',prediction=None,work=spent,tried=tried,mode=None)
        _,m,w=best; spent+=D[m]*V
        assert spent<=self.budget
        pred=X[m][q]@w
        if not np.isfinite(pred).all():
            return dict(status='UNKNOWN',prediction=None,work=spent,tried=tried,mode=None)
        return dict(status='CANDIDATE',prediction=int(pred.argmax()),work=spent,tried=tried,mode=m)
