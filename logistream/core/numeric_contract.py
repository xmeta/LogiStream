"""Shared numerical input contract; float64 reference, not interval arithmetic."""
import numpy as np


def real_array(x):
    """Normalize real numeric inputs without silent lossy integer/extended casts."""
    x=np.asarray(x)
    if x.dtype.kind not in 'iuf' or not np.isfinite(x).all():
        raise ValueError('expected finite real numeric array')
    if x.dtype.kind=='i' and np.any(x < -(2**53)):
        raise ValueError('integer outside exact float64 range')
    if x.dtype.kind in 'iu' and np.any(x > 2**53):
        raise ValueError('integer outside exact float64 range')
    with np.errstate(over='ignore',invalid='ignore'):
        out=x.astype(np.float64,copy=False)
    if not np.isfinite(out).all() or (x.dtype.kind=='f' and x.dtype.itemsize>8 and not np.array_equal(out.astype(x.dtype),x)):
        raise ValueError('lossy float64 conversion')
    return out


def event_inputs(keys,values,alpha,beta,state=None):
    k,y,a,b=map(real_array,(keys,values,alpha,beta))
    if k.ndim!=2 or y.ndim!=2 or a.ndim!=1 or b.ndim!=1:
        raise ValueError('event dimensions')
    n,d=k.shape
    if len(y)!=n or a.shape!=(n,) or b.shape!=(n,):
        raise ValueError('event shape/length')
    if state is None:
        return k,y,a,b
    s=real_array(state)
    if s.shape!=(y.shape[1],d):
        raise ValueError('state shape')
    return k,y,a,b,s


def check_contraction(a,b,norm):
    """Check the actual nonexpansion inequality, not only a unit-norm tolerance.
    The formula is real-arithmetic; computed norms are not certified intervals.
    """
    with np.errstate(over='ignore',invalid='ignore'):
        product=b*norm*norm
    if not (np.isfinite(norm).all() and np.isfinite(product).all() and
            np.all((a>=0)&(a<=1)) and np.all((b>=0)&(b<=2*a)) and
            np.all(norm<=1+1e-12) and np.all(product<=2*a)):
        raise ValueError('nonexpansion assumptions')


def checked_basis(basis,d):
    u=real_array(basis)
    if u.ndim!=2 or u.shape[0]!=d or u.shape[1]>d or not np.allclose(u.T@u,np.eye(u.shape[1]),atol=1e-12,rtol=0):
        raise ValueError('basis not orthonormal')
    return u
