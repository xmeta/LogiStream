"""Reference affine delta transitions. Edits replace independent events, not contextual tokens."""
import numpy as np
from logistream.core.numeric_contract import real_array, event_inputs, check_contraction, checked_basis, integer_parameter, edit_inputs, state_input, checked_index

def replay(keys, values, alpha, beta, state):
    keys,values,alpha,beta,state=event_inputs(keys,values,alpha,beta,state)
    s = state.copy()
    for k,v,a,b in zip(keys,values,alpha,beta,strict=True):
        s = a*s+b*np.outer(v-s@k,k)
    if not np.isfinite(s).all(): raise ValueError('nonfinite replay')
    return s

def identity(r,v): return 1.,np.eye(r),np.zeros((v,r))

def checked_summary(summary):
    g,R,C=summary
    if not (np.isfinite(g) and np.isfinite(R).all() and np.isfinite(C).all()):
        raise ValueError('nonfinite summary')
    return summary


def compose(left,right):
    a,R,C=left; b,T,F=right
    with np.errstate(over='ignore',invalid='ignore'):
        return checked_summary((a*b,R@T,C@T+F))

def summarize(keys,values,alpha,beta):
    keys,values,alpha,beta=event_inputs(keys,values,alpha,beta)
    g,R,C=identity(keys.shape[1],values.shape[1])
    for k,y,a,b in zip(keys,values,alpha,beta,strict=True):
        R=a*R-b*np.outer(R@k,k)
        C=a*C+b*np.outer(y-C@k,k)
        g*=a
    return checked_summary((g,R,C))

def apply(summary,state,basis=None):
    g,R,C=summary
    if basis is None: return state@R+C
    return g*state+((state@basis)@(R-g*np.eye(R.shape[0]))+C)@basis.T

class Tree:
    def __init__(self,keys,values,alpha,beta,block,basis=None):
        keys,values,alpha,beta=event_inputs(keys,values,alpha,beta)
        self.block=integer_parameter(block,1)
        self.keys=keys.copy(); self.values=values.copy(); self.alpha=alpha.copy(); self.beta=beta.copy()
        self.basis=None if basis is None else checked_basis(basis,keys.shape[1]).copy()
        self.r=keys.shape[1] if self.basis is None else self.basis.shape[1]; self.v=values.shape[1]
        self.n=(len(keys)+self.block-1)//self.block; self.size=1<<(max(1,self.n)-1).bit_length(); self.nodes=[None]*(2*self.size)
        for i in range(self.size): self.nodes[self.size+i]=self.leaf(i) if i<self.n else identity(self.r,self.v)
        for i in range(self.size-1,0,-1): self.nodes[i]=compose(self.nodes[2*i],self.nodes[2*i+1])
    def leaf(self,i):
        sl=slice(i*self.block,(i+1)*self.block); k=self.keys[sl]
        if self.basis is not None: k=k@self.basis
        return summarize(k,self.values[sl],self.alpha[sl],self.beta[sl])
    def replace(self,i,k,y,a,b):
        i=checked_index(i,len(self.keys))
        k,y,a,b=edit_inputs(k,y,a,b,self.keys.shape[1],self.v)
        old=(self.keys[i].copy(),self.values[i].copy(),self.alpha[i],self.beta[i])
        updates={}
        try:
            self.keys[i],self.values[i],self.alpha[i],self.beta[i]=k,y,a,b
            j=self.size+i//self.block; updates[j]=self.leaf(i//self.block)
            while j>1:
                j//=2
                updates[j]=compose(updates.get(2*j,self.nodes[2*j]),updates.get(2*j+1,self.nodes[2*j+1]))
            if not all(np.isfinite(g) and np.isfinite(R).all() and np.isfinite(C).all() for g,R,C in updates.values()):
                raise ValueError('nonfinite summary')
        except Exception:
            self.keys[i],self.values[i],self.alpha[i],self.beta[i]=old
            raise
        for j,node in updates.items(): self.nodes[j]=node
        return len(updates)-1
    def final(self,s):
        s=state_input(s,self.keys.shape[1],self.v)
        result=apply(self.nodes[1],s,self.basis)
        if not np.isfinite(result).all(): raise ValueError('nonfinite state')
        return result
    def payload(self): return sum(8+R.nbytes+C.nbytes for g,R,C in self.nodes[1:])+(0 if self.basis is None else self.basis.nbytes)

class Checkpoints:
    """Cache block boundaries; after an edit reuse prefix and replay suffix."""
    def __init__(self,keys,values,alpha,beta,block,state):
        keys,values,alpha,beta,state=event_inputs(keys,values,alpha,beta,state)
        self.block=integer_parameter(block,1)
        self.keys=keys.copy(); self.values=values.copy(); self.alpha=alpha.copy(); self.beta=beta.copy()
        self.states=[state.copy()]; self.rebuild(0)
    def rebuild(self,j):
        j=checked_index(j,len(self.states))
        states=[]; state=self.states[j]
        for i in range(j*self.block,len(self.keys),self.block):
            sl=slice(i,i+self.block)
            state=replay(self.keys[sl],self.values[sl],self.alpha[sl],self.beta[sl],state)
            states.append(state)
        self.states[j+1:]=states
    def replace(self,i,k,y,a,b):
        i=checked_index(i,len(self.keys))
        k,y,a,b=edit_inputs(k,y,a,b,self.keys.shape[1],self.values.shape[1])
        old=(self.keys[i].copy(),self.values[i].copy(),self.alpha[i],self.beta[i])
        start=i//self.block+1; suffix=self.states[start:]
        try:
            self.keys[i],self.values[i],self.alpha[i],self.beta[i]=k,y,a,b
            self.rebuild(start-1)
        except Exception:
            self.keys[i],self.values[i],self.alpha[i],self.beta[i]=old
            self.states[start:]=suffix
            raise
    def final(self): return self.states[-1]
    def payload(self): return sum(s.nbytes for s in self.states)

def projected_error_bound(keys,values,alpha,beta,basis,state):
    """Real-arithmetic projection bound, not a floating-point roundoff bound."""
    keys,values,alpha,beta,state=event_inputs(keys,values,alpha,beta,state)
    basis=checked_basis(basis,keys.shape[1])
    proj=(keys@basis)@basis.T; M=float(np.linalg.norm(state)); E=0.
    check_contraction(alpha,beta,np.linalg.norm(keys,axis=1))
    check_contraction(alpha,beta,np.linalg.norm(proj,axis=1))
    for k,p,y,a,b in zip(keys,proj,values,alpha,beta,strict=True):
        resid=np.linalg.norm(k-p); Y=np.linalg.norm(y)
        E=a*E+b*resid*((np.linalg.norm(k)+np.linalg.norm(p))*M+Y)
        M=a*M+b*Y*np.linalg.norm(p)
    if not np.isfinite([M,E]).all(): raise ValueError('nonfinite bound')
    return float(E)

class ReducedCheckpoints:
    """Strong same-subspace baseline: cache reduced states and scalar decay."""
    def __init__(self,keys,values,alpha,beta,block,state,basis):
        keys,values,alpha,beta,state=event_inputs(keys,values,alpha,beta,state)
        self.block=integer_parameter(block,1)
        basis=checked_basis(basis,keys.shape[1])
        self.basis=basis.copy(); self.state=state.copy()
        with np.errstate(over='ignore',invalid='ignore'):
            reduced=state@basis
            self.outside=state-reduced@basis.T
            self.keys=keys@basis
        if not all(np.isfinite(x).all() for x in (reduced,self.outside,self.keys)):
            raise ValueError('nonfinite reduced cache')
        self.values=values.copy(); self.alpha=alpha.copy(); self.beta=beta.copy()
        self.states=[reduced]; self.gates=[1.]; self.rebuild(0)
    def rebuild(self,j):
        j=checked_index(j,len(self.states))
        # Stage the suffix before publishing any derived cache data.
        states=[]; gates=[]; state=self.states[j]; gate=self.gates[j]
        for i in range(j*self.block,len(self.keys),self.block):
            sl=slice(i,i+self.block)
            state=replay(self.keys[sl],self.values[sl],self.alpha[sl],self.beta[sl],state)
            with np.errstate(over='ignore',invalid='ignore'):
                gate=gate*float(np.prod(self.alpha[sl]))
            if not np.isfinite(gate): raise ValueError('nonfinite reduced decay')
            states.append(state); gates.append(gate)
        self._checked_final(state,gate)
        self.states[j+1:]=states; self.gates[j+1:]=gates
    def replace(self,i,k,y,a,b):
        i=checked_index(i,len(self.keys))
        k,y,a,b=edit_inputs(k,y,a,b,self.basis.shape[0],self.values.shape[1])
        old=(self.keys[i].copy(),self.values[i].copy(),self.alpha[i],self.beta[i])
        start=i//self.block+1; suffix=self.states[start:]; gates=self.gates[start:]
        try:
            self.keys[i],self.values[i],self.alpha[i],self.beta[i]=k@self.basis,y,a,b
            self.rebuild(start-1)
        except Exception:
            self.keys[i],self.values[i],self.alpha[i],self.beta[i]=old
            self.states[start:]=suffix; self.gates[start:]=gates
            raise
    def _checked_final(self,state,gate):
        with np.errstate(over='ignore',invalid='ignore'):
            result=gate*self.outside+state@self.basis.T
        if not np.isfinite(result).all(): raise ValueError('nonfinite reduced state')
        return result
    def final(self): return self._checked_final(self.states[-1],self.gates[-1])
    def payload(self): return sum(s.nbytes+8 for s in self.states)+self.basis.nbytes+self.outside.nbytes


def bound_compose(left,right):
    """Compose (M,E)->(g M+c,g E+h M+j) in chronological order."""
    g,c,h,j=left; G,C,H,J=right
    return G*g,G*c+C,G*h+H*g,G*j+H*c+J


class CertificateTree:
    """Input-only projection error bound; scalar tree, no finite-precision proof."""
    def __init__(self,keys,values,alpha,beta,block,basis):
        keys,values,alpha,beta=event_inputs(keys,values,alpha,beta)
        basis=checked_basis(basis,keys.shape[1])
        self.block=integer_parameter(block,1)
        self.keys=keys.copy(); self.values=values.copy(); self.alpha=alpha.copy(); self.beta=beta.copy(); self.basis=basis.copy()
        n=(len(keys)+self.block-1)//self.block; self.size=1<<(max(1,n)-1).bit_length(); self.nodes=[(1.,0.,0.,0.)]*(2*self.size)
        for i in range(n): self.nodes[self.size+i]=self.leaf(i)
        for j in range(self.size-1,0,-1): self.nodes[j]=bound_compose(self.nodes[2*j],self.nodes[2*j+1])
        if not all(np.isfinite(v).all() for v in self.nodes): raise ValueError('nonfinite certificate')
    def leaf(self,i):
        sl=slice(i*self.block,(i+1)*self.block); k=self.keys[sl]; p=(k@self.basis)@self.basis.T; y=self.values[sl]
        nk=np.linalg.norm(k,axis=1); np_=np.linalg.norm(p,axis=1); ny=np.linalg.norm(y,axis=1); residual=np.linalg.norm(k-p,axis=1)
        check_contraction(self.alpha[sl],self.beta[sl],nk)
        check_contraction(self.alpha[sl],self.beta[sl],np_)
        result=(1.,0.,0.,0.)
        for a,b,K,P,Y,r in zip(self.alpha[sl],self.beta[sl],nk,np_,ny,residual,strict=True):
            if not np.isfinite([Y,r]).all(): raise ValueError('nonfinite certificate input')
            result=bound_compose(result,(float(a),float(b*Y*P),float(b*r*(K+P)),float(b*r*Y)))
        return result
    def replace(self,i,k,y,a,b):
        i=checked_index(i,len(self.keys))
        k,y,a,b=edit_inputs(k,y,a,b,self.keys.shape[1],self.values.shape[1])
        check_contraction(a,b,np.linalg.norm(k))
        check_contraction(a,b,np.linalg.norm((k@self.basis)@self.basis.T))
        old=(self.keys[i].copy(),self.values[i].copy(),self.alpha[i],self.beta[i])
        updates={}
        try:
            self.keys[i]=k; self.values[i]=y; self.alpha[i]=a; self.beta[i]=b
            j=self.size+i//self.block
            updates[j]=self.leaf(i//self.block)
            while j>1:
                j//=2
                updates[j]=bound_compose(updates.get(2*j,self.nodes[2*j]),updates.get(2*j+1,self.nodes[2*j+1]))
            if not all(np.isfinite(v).all() for v in updates.values()):
                raise ValueError('nonfinite certificate')
        except Exception:
            self.keys[i],self.values[i],self.alpha[i],self.beta[i]=old
            raise
        for j,node in updates.items(): self.nodes[j]=node
    def bound(self,state):
        state=real_array(state)
        if state.shape!=(self.values.shape[1],self.keys.shape[1]): raise ValueError('state shape')
        _,_,h,j=self.nodes[1]; result=float(h*np.linalg.norm(state)+j)
        if not np.isfinite(result): raise ValueError('nonfinite bound')
        return result
    def coefficient_payload(self): return 4*8*(2*self.size-1)
