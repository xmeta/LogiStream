"""Lazy, hard-work-budget selective candidate router; no query label parameter.
Work is the declared proxy, not a bound on time or memory.
"""
import numpy as np
from logistream.experiments.routing_experiment import X,D,C,V,MODES

class BudgetRouter:
    def __init__(self,budget,early=.2,accept=.1):
        if not np.isfinite(budget) or budget<0: raise ValueError('budget')
        self.budget=budget; self.early=early; self.accept=accept
    def predict(self,tr,va,q,ytr,yva):
        if len(set(tr))!=len(tr) or len(set(va))!=len(va) or set(tr)&set(va) or q in set(tr)|set(va): raise ValueError('split overlap')
        if len(tr)!=64 or len(va)!=32 or ytr.shape!=(64,V) or yva.shape!=(32,V): raise ValueError('shape')
        spent=0.; best=None; tried=[]
        for m in MODES:
            # Reserve one read at maximum expert width before initiating a fit.
            if spent+C[m]+max(D.values())*V>self.budget: break
            a=X[m][tr]; w=np.linalg.solve(a.T@a+.01*np.eye(D[m]),a.T@ytr); p=X[m][va]@w
            spent+=C[m]; tried.append(m)
            score=float(np.sum((p-yva)**2)/max(np.sum(yva**2),1e-12))
            if best is None or score<best[0]: best=(score,m,w)
            if score<=self.early: break
        if best is None or best[0]>self.accept: return dict(status='UNKNOWN',prediction=None,work=spent,tried=tried,mode=None)
        _,m,w=best; spent+=D[m]*V
        assert spent<=self.budget
        return dict(status='CANDIDATE',prediction=int((X[m][q]@w).argmax()),work=spent,tried=tried,mode=m)
