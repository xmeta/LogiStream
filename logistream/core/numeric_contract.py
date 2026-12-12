"""Shared numerical input contract; float64 reference, not interval arithmetic."""
import numpy as np


def real_array(x):
    """Normalize real numeric inputs without silent lossy integer/extended casts."""
    # Validate sequence leaves before NumPy infers a common dtype. Otherwise a
    # large integer mixed with a float may round before the range check.
    if isinstance(x,(list,tuple)):
        for item in np.asarray(x,dtype=object).flat:
            real_scalar(item)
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


def real_scalar(x, *, allow_positive_inf=False):
    """Accept only rank-zero real numeric values, never bool or complex."""
    raw=np.asarray(x)
    if raw.ndim!=0 or raw.dtype.kind not in 'iuf':
        raise ValueError('expected real scalar')
    if allow_positive_inf and raw.dtype.kind=='f' and np.isposinf(raw):
        return float('inf')
    return float(real_array(raw))


def integer_parameter(x,minimum=0):
    if not isinstance(x,(int,np.integer)) or isinstance(x,(bool,np.bool_)) or x<minimum:
        raise ValueError('integer parameter')
    return int(x)


def checked_index(x,length):
    """Single integer position only; no NumPy advanced indexing."""
    if not isinstance(x,(int,np.integer)) or isinstance(x,(bool,np.bool_)):
        raise ValueError('index must be an integer')
    i=int(x)
    if not 0<=i<length: raise IndexError(i)
    return i


def edit_inputs(k,y,a,b,d,v):
    k,y=map(real_array,(k,y))
    if k.shape!=(d,) or y.shape!=(v,):
        raise ValueError('edit shape')
    return k,y,real_scalar(a),real_scalar(b)


def state_input(state,d,v):
    s=real_array(state)
    if s.shape!=(v,d): raise ValueError('state shape')
    return s


_NO_STATE=object()


def event_inputs(keys,values,alpha,beta,state=_NO_STATE):
    k,y,a,b=map(real_array,(keys,values,alpha,beta))
    if k.ndim!=2 or y.ndim!=2 or a.ndim!=1 or b.ndim!=1:
        raise ValueError('event dimensions')
    n,d=k.shape
    if len(y)!=n or a.shape!=(n,) or b.shape!=(n,):
        raise ValueError('event shape/length')
    if state is _NO_STATE:
        return k,y,a,b
    return k,y,a,b,state_input(state,d,y.shape[1])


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
