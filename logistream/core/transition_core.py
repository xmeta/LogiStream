"""Reference affine delta transitions. Edits replace independent events, not contextual tokens."""
import numpy as np

def replay(keys, values, alpha, beta, state):
    s = state.copy()
    for k,v,a,b in zip(keys,values,alpha,beta,strict=True):
        s = a*s+b*np.outer(v-s@k,k)
    return s

def identity(r,v): return 1.,np.eye(r),np.zeros((v,r))

def compose(left,right):
    a,R,C=left; b,T,F=right
    return a*b,R@T,C@T+F

def summarize(keys,values,alpha,beta):
    g,R,C=identity(keys.shape[1],values.shape[1])
    for k,y,a,b in zip(keys,values,alpha,beta,strict=True):
        R=a*R-b*np.outer(R@k,k)
        C=a*C+b*np.outer(y-C@k,k)
        g*=a
    return g,R,C

def apply(summary,state,basis=None):
    g,R,C=summary
    if basis is None: return state@R+C
    return g*state+((state@basis)@(R-g*np.eye(R.shape[0]))+C)@basis.T

class Tree:
    def __init__(self,keys,values,alpha,beta,block,basis=None):
        self.keys=keys.copy(); self.values=values.copy(); self.alpha=alpha.copy(); self.beta=beta.copy(); self.block=block
        self.basis=None if basis is None else basis.copy()
        if basis is not None and not np.allclose(basis.T@basis,np.eye(basis.shape[1]),atol=1e-12,rtol=0): raise ValueError('basis not orthonormal')
        self.r=keys.shape[1] if basis is None else basis.shape[1]; self.v=values.shape[1]
        self.n=(len(keys)+block-1)//block; self.size=1<<(self.n-1).bit_length(); self.nodes=[None]*(2*self.size)
        for i in range(self.size): self.nodes[self.size+i]=self.leaf(i) if i<self.n else identity(self.r,self.v)
        for i in range(self.size-1,0,-1): self.nodes[i]=compose(self.nodes[2*i],self.nodes[2*i+1])
    def leaf(self,i):
        sl=slice(i*self.block,(i+1)*self.block); k=self.keys[sl]
        if self.basis is not None: k=k@self.basis
        return summarize(k,self.values[sl],self.alpha[sl],self.beta[sl])
    def replace(self,i,k,y,a,b):
        if not 0<=i<len(self.keys): raise IndexError(i)
        self.keys[i]=k; self.values[i]=y; self.alpha[i]=a; self.beta[i]=b
        j=self.size+i//self.block; self.nodes[j]=self.leaf(i//self.block); combines=0
        while j>1:
            j//=2; self.nodes[j]=compose(self.nodes[2*j],self.nodes[2*j+1]); combines+=1
        return combines
    def final(self,s): return apply(self.nodes[1],s,self.basis)
    def payload(self): return sum(8+R.nbytes+C.nbytes for g,R,C in self.nodes[1:])+(0 if self.basis is None else self.basis.nbytes)

class Checkpoints:
    """Cache block boundaries; after an edit reuse prefix and replay suffix."""
    def __init__(self,keys,values,alpha,beta,block,state):
        self.keys=keys.copy(); self.values=values.copy(); self.alpha=alpha.copy(); self.beta=beta.copy(); self.block=block
        self.states=[state.copy()]; self.rebuild(0)
    def rebuild(self,j):
        del self.states[j+1:]
        for i in range(j*self.block,len(self.keys),self.block):
            sl=slice(i,i+self.block); self.states.append(replay(self.keys[sl],self.values[sl],self.alpha[sl],self.beta[sl],self.states[-1]))
    def replace(self,i,k,y,a,b):
        self.keys[i]=k; self.values[i]=y; self.alpha[i]=a; self.beta[i]=b; self.rebuild(i//self.block)
    def final(self): return self.states[-1]
    def payload(self): return sum(s.nbytes for s in self.states)

def projected_error_bound(keys,values,alpha,beta,basis,state):
    """Real-arithmetic projection bound, not a floating-point roundoff bound."""
    proj=(keys@basis)@basis.T; M=float(np.linalg.norm(state)); E=0.
    for k,p,y,a,b in zip(keys,proj,values,alpha,beta,strict=True):
        if not(0<=a<=1 and 0<=b<=2*a and np.linalg.norm(k)<=1+1e-12): raise ValueError('nonexpansion assumptions')
        resid=np.linalg.norm(k-p); Y=np.linalg.norm(y)
        E=a*E+b*resid*((np.linalg.norm(k)+np.linalg.norm(p))*M+Y)
        M=a*M+b*Y*np.linalg.norm(p)
    return float(E)

class ReducedCheckpoints:
    """Strong same-subspace baseline: cache reduced states and scalar decay."""
    def __init__(self,keys,values,alpha,beta,block,state,basis):
        self.basis=basis.copy(); self.state=state.copy(); self.outside=state-(state@basis)@basis.T
        self.keys=keys@basis; self.values=values.copy(); self.alpha=alpha.copy(); self.beta=beta.copy(); self.block=block
        self.states=[state@basis]; self.gates=[1.]; self.rebuild(0)
    def rebuild(self,j):
        del self.states[j+1:]; del self.gates[j+1:]
        for i in range(j*self.block,len(self.keys),self.block):
            sl=slice(i,i+self.block)
            self.states.append(replay(self.keys[sl],self.values[sl],self.alpha[sl],self.beta[sl],self.states[-1]))
            self.gates.append(self.gates[-1]*float(np.prod(self.alpha[sl])))
    def replace(self,i,k,y,a,b):
        self.keys[i]=k@self.basis; self.values[i]=y; self.alpha[i]=a; self.beta[i]=b
        self.rebuild(i//self.block)
    def final(self): return self.gates[-1]*self.outside+self.states[-1]@self.basis.T
    def payload(self): return sum(s.nbytes+8 for s in self.states)+self.basis.nbytes+self.outside.nbytes


def bound_compose(left,right):
    """Compose (M,E)->(g M+c,g E+h M+j) in chronological order."""
    g,c,h,j=left; G,C,H,J=right
    return G*g,G*c+C,G*h+H*g,G*j+H*c+J


class CertificateTree:
    """Input-only projection error bound; scalar tree, no finite-precision proof."""
    def __init__(self,keys,values,alpha,beta,block,basis):
        self.keys=keys.copy(); self.values=values.copy(); self.alpha=alpha.copy(); self.beta=beta.copy(); self.basis=basis.copy(); self.block=block
        if not np.allclose(basis.T@basis,np.eye(basis.shape[1]),atol=1e-12,rtol=0): raise ValueError('basis not orthonormal')
        n=(len(keys)+block-1)//block; self.size=1<<(n-1).bit_length(); self.nodes=[(1.,0.,0.,0.)]*(2*self.size)
        for i in range(n): self.nodes[self.size+i]=self.leaf(i)
        for j in range(self.size-1,0,-1): self.nodes[j]=bound_compose(self.nodes[2*j],self.nodes[2*j+1])
    def leaf(self,i):
        sl=slice(i*self.block,(i+1)*self.block); k=self.keys[sl]; p=(k@self.basis)@self.basis.T; y=self.values[sl]
        nk=np.linalg.norm(k,axis=1); np_=np.linalg.norm(p,axis=1); ny=np.linalg.norm(y,axis=1); residual=np.linalg.norm(k-p,axis=1)
        result=(1.,0.,0.,0.)
        for a,b,K,P,Y,r in zip(self.alpha[sl],self.beta[sl],nk,np_,ny,residual,strict=True):
            if not (np.isfinite([a,b,K,P,Y,r]).all() and 0<=a<=1 and 0<=b<=2*a and K<=1+1e-12): raise ValueError('nonexpansion assumptions')
            result=bound_compose(result,(float(a),float(b*Y*P),float(b*r*(K+P)),float(b*r*Y)))
        return result
    def replace(self,i,k,y,a,b):
        if not 0<=i<len(self.keys): raise IndexError(i)
        k,y=np.asarray(k),np.asarray(y)
        if k.shape!=self.keys[i].shape or y.shape!=self.values[i].shape or np.ndim(a)!=0 or np.ndim(b)!=0:
            raise ValueError('edit shape')
        if not all(np.all(np.isfinite(x)) for x in (k,y,a,b)):
            raise ValueError('nonfinite edit')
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
        _,_,h,j=self.nodes[1]; return float(h*np.linalg.norm(state)+j)
    def coefficient_payload(self): return 4*8*(2*self.size-1)
