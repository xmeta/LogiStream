"""Local-basis affine summaries and state-dependent real-arithmetic error bounds.
All input coefficients are fixed; SVD rank tests are numerical, not exact proofs.
"""
import numpy as np
from logistream.core.transition_core import replay, summarize, compose, apply, Tree, checked_summary
from logistream.core.numeric_contract import real_array, event_inputs, check_contraction, checked_basis, real_scalar, integer_parameter, edit_inputs, state_input, checked_index


def span(rows, tol=1e-12):
    rows=real_array(rows); tol=real_scalar(tol)
    if rows.ndim!=2 or tol<=0: raise ValueError('span shape/tolerance')
    _, s, vt = np.linalg.svd(rows, full_matrices=False)
    return vt[s > tol * max(1., float(s[0]) if len(s) else 0.)].T.copy()


def top_basis(rows, r, tol=1e-12):
    """Orthonormal d x r basis: numerically significant right-singular directions, then
    a deterministic completion from canonical axes (Gram-Schmidt).

    Directions of near-zero singular value are rounding noise whose orientation depends on
    the BLAS/LAPACK build, so they are never taken from the SVD.
    """
    rows=real_array(rows); r=integer_parameter(r); tol=real_scalar(tol)
    if rows.ndim!=2 or r>rows.shape[1] or tol<=0:
        raise ValueError('basis shape/rank/tolerance')
    d = rows.shape[1]
    if r==0: return np.zeros((d,0))
    _, sv, vt = np.linalg.svd(rows, full_matrices=False)
    keep = int(np.sum(sv[:r] > tol * max(1., float(sv[0]) if len(sv) else 0.)))
    cols = [vt[i] for i in range(keep)]
    # Preserve the historical well-conditioned axis choices; a second pass
    # covers diffuse complements for which no axis has residual norm > .5.
    for cutoff in (.5, max(1e-12, 32*d*np.finfo(float).eps)):
        for i in range(d):
            if len(cols) == r: break
            e = np.zeros(d); e[i] = 1.
            for _ in range(2):
                for c in cols: e = e - (c @ e) * c
            n = float(np.linalg.norm(e))
            if n > cutoff: cols.append(e / n)
    if len(cols)!=r: raise ValueError('could not complete requested rank')
    u=np.array(cols).T
    if not np.allclose(u.T@u,np.eye(r),atol=1e-12,rtol=0): raise ValueError('nonorthogonal completion')
    return u


def lift(summary, old, new):
    """Represent the same map in a containing orthonormal subspace."""
    g,R,C = summary
    T = new.T @ old
    with np.errstate(over='ignore',invalid='ignore'):
        return checked_summary((g, g*np.eye(new.shape[1])+T@(R-g*np.eye(old.shape[1]))@T.T, C@T.T))


class LocalTree:
    """Cap cached rank; nonrepresentable nodes stay split; raw leaves replay.
    Numerical rank detection assumes exact subspaces up to rounding. No truncation
    of above-tolerance singular directions. All input arrays retained for edits.
    """
    def __init__(self, keys, values, alpha, beta, block=32, cap=16, merge=True):
        keys,values,alpha,beta=event_inputs(keys,values,alpha,beta)
        if len(keys)==0: raise ValueError('empty LocalTree')
        self.block=integer_parameter(block,1); self.cap=integer_parameter(cap)
        if not isinstance(merge,(bool,np.bool_)): raise ValueError('merge flag')
        self.keys=keys.copy(); self.values=values.copy(); self.alpha=alpha.copy(); self.beta=beta.copy()
        self.merge=bool(merge); self.n=(len(keys)+self.block-1)//self.block
        self.size=1<<(self.n-1).bit_length(); self.nodes=[None]*(2*self.size)
        for i in range(self.size): self.nodes[self.size+i]=self.leaf(i)
        for i in range(self.size-1,0,-1): self.nodes[i]=self.combine(i)
    def leaf(self,i):
        sl=slice(i*self.block,(i+1)*self.block); k=self.keys[sl]; y=self.values[sl]
        if len(k)==0: return np.zeros((self.keys.shape[1],0)), (1.,np.zeros((0,0)),np.zeros((self.values.shape[1],0)))
        u=span(k)
        if u.shape[1]>self.cap: return None
        return u,summarize(k@u,y,self.alpha[sl],self.beta[sl])
    def combine(self,i):
        if not self.merge: return None
        a,b=self.nodes[2*i],self.nodes[2*i+1]
        if a is None or b is None: return None
        u=span(np.concatenate((a[0],b[0]),axis=1).T)
        if u.shape[1]>self.cap: return None
        return u,compose(lift(a[1],a[0],u),lift(b[1],b[0],u))
    def replace(self,i,k,y,a,b):
        i=checked_index(i,len(self.keys))
        k,y,a,b=edit_inputs(k,y,a,b,self.keys.shape[1],self.values.shape[1])
        old=(self.keys[i].copy(),self.values[i].copy(),self.alpha[i],self.beta[i])
        changed={}
        try:
            self.keys[i],self.values[i],self.alpha[i],self.beta[i]=k,y,a,b
            j=self.size+i//self.block; changed[j]=self.nodes[j]; self.nodes[j]=self.leaf(i//self.block)
            while j>1:
                j//=2; changed[j]=self.nodes[j]; self.nodes[j]=self.combine(j)
            if not all(node is None or (np.isfinite(node[1][0]) and np.isfinite(node[1][1]).all() and np.isfinite(node[1][2]).all()) for node in (self.nodes[j] for j in changed)):
                raise ValueError('nonfinite summary')
        except Exception:
            self.keys[i],self.values[i],self.alpha[i],self.beta[i]=old
            for j,node in changed.items(): self.nodes[j]=node
            raise
    def final(self,s):
        s=state_input(s,self.keys.shape[1],self.values.shape[1])
        used=raw=0
        def visit(j,s):
            nonlocal used,raw
            level=j.bit_length()-1
            if (j-(1<<level))*(self.size>>level)>=self.n: return s
            if self.nodes[j] is not None:
                u,f=self.nodes[j]; used+=1; return apply(f,s,u)
            if j>=self.size:
                i=j-self.size; sl=slice(i*self.block,(i+1)*self.block); raw+=len(self.keys[sl])
                return replay(self.keys[sl],self.values[sl],self.alpha[sl],self.beta[sl],s)
            return visit(2*j+1,visit(2*j,s))
        result=visit(1,s)
        if not np.isfinite(result).all(): raise ValueError('nonfinite state')
        return result,used,raw
    def payload(self):
        return sum(u.nbytes+8+R.nbytes+C.nbytes for node in self.nodes if node is not None for u,(g,R,C) in [node])


def defect_step(k,y,a,b,u,H,outside,g):
    """Exact local defect norm in real arithmetic, evaluated at projected state.
    H = S_hat U, S_hat (I-UU^T) = g outside.
    """
    z=u.T@k; q=k-u@z; w=g*(outside@q); residual=y-H@z-w
    defect=b*np.hypot(np.linalg.norm(residual)*np.linalg.norm(q),np.linalg.norm(w)*np.linalg.norm(z))
    return float(defect), a*H+b*np.outer(y-H@z,z), a*g


def _block_inputs(keys,values,alpha,beta,state):
    keys,values,alpha,beta,state=event_inputs(keys,values,alpha,beta,state)
    check_contraction(alpha,beta,np.linalg.norm(keys,axis=1))
    return keys,values,alpha,beta,state


def projected_block(keys,values,alpha,beta,u,state,E=0.):
    """Return approximate state and posteriori bound with nonexpansive gates.
    Also return input-only comparison bound starting from the same state/error.
    This checks every key, so its arithmetic cost is not free.
    """
    keys,values,alpha,beta,state=_block_inputs(keys,values,alpha,beta,state)
    u=checked_basis(u,keys.shape[1])
    check_contraction(alpha,beta,np.linalg.norm(keys@u,axis=1))
    check_contraction(alpha,beta,np.linalg.norm((keys@u)@u.T,axis=1))
    E=real_scalar(E)
    if E<0: raise ValueError('error')
    H=state@u; outside=state-H@u.T; g=1.; old=E; M=float(np.linalg.norm(state))
    for k,y,a,b in zip(keys,values,alpha,beta,strict=True):
        z=u.T@k; rho=np.linalg.norm(k-u@z); K=np.linalg.norm(k); P=np.linalg.norm(z); Y=np.linalg.norm(y)
        old=a*old+b*rho*((K+P)*M+Y); M=a*M+b*Y*P
        defect,H,g=defect_step(k,y,a,b,u,H,outside,g); E=a*E+defect
    result=H@u.T+g*outside
    if not np.isfinite(result).all() or not np.isfinite([E,old]).all():
        raise ValueError('nonfinite result/bound')
    return result,float(E),float(old)


def budget_block(keys,values,alpha,beta,state,E,eps,ranks,method='adaptive',prior=None):
    """Block barrier only: current block already observed. Test ranks in order.
    Reject unsafe approximation; exact replay contracts prior error but does not erase it.
    """
    E,eps=map(real_scalar,(E,eps))
    if not 0<=E<=eps: raise ValueError('initial budget')
    keys,values,alpha,beta,state=_block_inputs(keys,values,alpha,beta,state)
    if method=='adaptive': _,_,vt=np.linalg.svd(keys,full_matrices=False); basis=vt.T
    elif method=='prior':
        basis=checked_basis(prior,keys.shape[1])
    else: raise ValueError('method')
    trials=0
    for rank in ranks:
        rank=integer_parameter(rank)
        if rank>basis.shape[1]: continue
        trials+=1; u=basis[:,:rank]
        s,e,old=projected_block(keys,values,alpha,beta,u,state,E)
        if e<=eps: return s,e,rank,trials,old
    result=replay(keys,values,alpha,beta,state)
    error=float(E*np.prod(alpha))
    if not np.isfinite(result).all() or not np.isfinite(error): raise ValueError('nonfinite fallback')
    return result,error,None,trials,None
