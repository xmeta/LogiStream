"""Private #58 single-output affine reference; no model integration."""
import numpy as np
from fractions import Fraction

def step(w,b,x,c,y,threshold,budget):
    if not all(type(a) is np.ndarray and a.dtype == np.float64 and a.ndim == 1
               and 1 <= a.size <= 8 and np.isfinite(a).all()
               for a in (w,x,c)) or not w.shape == x.shape == c.shape:
        raise ValueError("finite equal float64 vectors of length 1..8")
    if not all(type(v) is float and np.isfinite(v) for v in (b,y,threshold,budget)):
        raise ValueError("finite float64 scalars required")
    if threshold < 0 or budget < 0:
        raise ValueError("negative threshold or budget")
    f=lambda v: Fraction.from_float(float(v))
    exact=lambda a: f(b)+sum(f(wi)*f(ai) for wi,ai in zip(w,a))
    mask=np.array([abs(f(xi)-f(ci))>f(threshold) for xi,ci in zip(x,c)])
    newc=np.where(mask,x,c)
    with np.errstate(over="ignore",invalid="ignore"):
        newy=float(y+np.dot(w[mask],(newc[mask]-c[mask])))
    if np.isfinite(newy):
        cache_error=abs(f(newy)-exact(newc))
        residual=sum(abs(f(wi)*(f(xi)-f(ci))) for wi,xi,ci in zip(w,x,newc))
        if cache_error+residual<=f(budget):
            return newc,newy,"sparse",cache_error,residual
    with np.errstate(over="ignore",invalid="ignore"):
        dense=float(np.dot(w,x)+b)
    if not np.isfinite(dense):
        raise ValueError("nonfinite dense result")
    # A refresh is an observed dense FP value, not an assertion of budget compliance.
    return x.copy(),dense,"refresh",abs(f(dense)-exact(x)),Fraction(0)
