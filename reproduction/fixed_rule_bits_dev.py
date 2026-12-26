"""Bounded lossless integer-sequence bitstring example for #89's MDL discussion.

Two fixed rule tags only, no rule discovery, search, learning or evaluation.
The grid 0..n-1 (n=3 or 4), expected tag and coding convention are external.
This counts payload bits, not Python memory, metadata or computation.
"""


def _tag(tag):
    if type(tag) is not int or tag not in (0,1):
        raise ValueError("fixed tag 0 or 1 required")


def _count(n):
    if type(n) is not int or n not in (3,4):
        raise ValueError("three or four values required")


def _integer(v,limit):
    if type(v) is not int or abs(v) > limit:
        raise ValueError("bounded exact integer required")


def _gamma_signed(v):
    _integer(v,32)
    z = 2*v-1 if v>0 else -2*v
    binary = format(z+1,"b")
    return "0"*(len(binary)-1)+binary


def _read_gamma(bits,offset):
    start = offset
    while offset<len(bits) and bits[offset]=="0":
        offset += 1
    zeros = offset-start
    end = offset+zeros+1
    if zeros>6 or end>len(bits):
        raise ValueError("truncated or out-of-range gamma")
    z = int(bits[offset:end],2)-1
    v = (z+1)//2 if z%2 else -(z//2)
    _integer(v,32)
    return v,end


def _predict(t,tag,c):
    return t if tag==0 else t+c*t*(t-1)*(t-2)


def encode(values,tag,c=None):
    """Fixed tag bit, optional coefficient, then one signed gamma per residual."""
    _tag(tag)
    if type(values) not in (tuple,list):
        raise ValueError("ordered values required")
    _count(len(values))
    if tag==0:
        if c is not None:
            raise ValueError("tag zero has no coefficient")
        bits = "0"
    else:
        _integer(c,2)
        bits = "1"+_gamma_signed(c)
    for t,v in enumerate(values):
        _integer(v,16)
        bits += _gamma_signed(v-_predict(t,tag,c))
    return bits


def decode(bits,n,tag):
    """Decode exactly the declared finite payload; refuse leftover bits."""
    _tag(tag)
    _count(n)
    if type(bits) is not str or not 1<=len(bits)<=64 or any(b not in "01" for b in bits):
        raise ValueError("bounded binary payload required")
    if bits[0]!=str(tag):
        raise ValueError("unexpected fixed tag")
    c,offset = None,1
    if tag==1:
        c,offset = _read_gamma(bits,offset)
        _integer(c,2)
    values = []
    for t in range(n):
        residual,offset = _read_gamma(bits,offset)
        value = _predict(t,tag,c)+residual
        _integer(value,16)
        values.append(value)
    if offset!=len(bits):
        raise ValueError("trailing bits")
    return tuple(values),c
