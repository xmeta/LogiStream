"""Lazy, hard-work-budget selective candidate router; no query label parameter.
Work is the declared proxy, not a bound on time or memory.
"""
import numpy as np
from logistream.core.routing_features import C, D, MODES, NTRAIN, NVAL, V, X
from logistream.core.numeric_contract import real_array, real_scalar

def validated_split(tr,va,q,ytr,yva):
    tr,va=np.asarray(tr),np.asarray(va)
    if tr.ndim!=1 or va.ndim!=1 or not np.issubdtype(tr.dtype,np.integer) or not np.issubdtype(va.dtype,np.integer) or not isinstance(q,(int,np.integer)) or isinstance(q,(bool,np.bool_)):
        raise ValueError('indices')
    n=len(X[MODES[0]])
    if not (0<=q<n and np.all((tr>=0)&(tr<n)) and np.all((va>=0)&(va<n))): raise ValueError('index range')
    if len(set(tr))!=len(tr) or len(set(va))!=len(va) or set(tr)&set(va) or q in set(tr)|set(va): raise ValueError('split overlap')
    ytr,yva=map(real_array,(ytr,yva))
    if len(tr)!=NTRAIN or len(va)!=NVAL or ytr.shape!=(NTRAIN,V) or yva.shape!=(NVAL,V): raise ValueError('shape')
    return tr,va,q,ytr,yva


def finite_score(pred,labels):
    """Return None if any squared-error intermediate is not representable."""
    with np.errstate(over='ignore',invalid='ignore',divide='ignore'):
        numerator=np.sum((pred-labels)**2)
        denominator=np.sum(labels**2)
        if not np.isfinite([numerator,denominator]).all(): return None
        score=float(numerator/max(denominator,1e-12))
    return score if np.isfinite(score) else None


class BudgetRouter:
    def __init__(self,budget,early=.2,accept=.1):
        budget=real_scalar(budget); early=real_scalar(early)
        accept=real_scalar(accept,allow_positive_inf=True)
        if budget<0: raise ValueError('budget')
        # Positive infinity is the explicit unfiltered finite-score reference mode.
        # Nonfinite scores/predictions still fail closed independently of thresholds.
        if early<0 or accept<0:
            raise ValueError('threshold')
        self.budget=budget; self.early=early; self.accept=accept
    def predict(self,tr,va,q,ytr,yva):
        tr,va,q,ytr,yva=validated_split(tr,va,q,ytr,yva)
        spent=0.; best=None; tried=[]
        for m in MODES:
            # Reserve one read at maximum expert width before initiating a fit.
            if spent+C[m]+max(D.values())*V>self.budget: break
            spent+=C[m]; tried.append(m)
            a=X[m][tr]
            with np.errstate(over='ignore',invalid='ignore'):
                w=np.linalg.solve(a.T@a+.01*np.eye(D[m]),a.T@ytr); p=X[m][va]@w
            score=finite_score(p,yva)
            if not np.isfinite(w).all() or not np.isfinite(p).all() or score is None:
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
