"""Private #57 exact scalar-gate reference for independent bounded toy events."""
from fractions import Fraction as F
import math


def q(x):
    if type(x) not in (int, float, F) or (type(x) is float and not math.isfinite(x)):
        raise ValueError("finite int, Fraction or float required")
    return F(x)


def vector(x):
    if type(x) not in (list, tuple) or not 1 <= len(x) <= 4:
        raise ValueError("toy vector size 1..4")
    return tuple(q(t) for t in x)


def matrix(x):
    if type(x) not in (list, tuple) or not 1 <= len(x) <= 4:
        raise ValueError("toy matrix size 1..4")
    rows = tuple(vector(r) for r in x)
    if len({len(r) for r in rows}) != 1:
        raise ValueError("ragged matrix")
    return rows


def event(k, v, alpha, erase, write):
    k, v = vector(k), vector(v)
    a, e, w = map(q, (alpha, erase, write))
    if not (0 <= a <= 1 and e >= 0 and w >= 0 and e*sum(t*t for t in k) <= 2*a):
        raise ValueError("outside exact nonexpansion domain")
    A = tuple(tuple(a*(i == j)-e*x*y for j,y in enumerate(k)) for i,x in enumerate(k))
    B = tuple(tuple(w*x*y for y in k) for x in v)
    return A, B


def multiply(A, C):
    if len(A[0]) != len(C):
        raise ValueError("matrix product shape")
    return tuple(tuple(sum(x*y for x,y in zip(r,c)) for c in zip(*C)) for r in A)


def add(B, D):
    if len(B) != len(D) or len(B[0]) != len(D[0]):
        raise ValueError("matrix sum shape")
    return tuple(tuple(x+y for x,y in zip(r,s)) for r,s in zip(B,D))


def compose(first, second):
    """Chronological composition of summaries returned by event/compose."""
    A, B = first
    C, D = second
    return multiply(A,C), add(multiply(B,C),D)


def apply(summary, state):
    """Apply a summary of fixed independent events; does not edit any state."""
    A, B = summary
    return add(multiply(matrix(state), A), B)
