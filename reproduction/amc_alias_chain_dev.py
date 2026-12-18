"""Finite two-hop LOCAL diagnostic for exact observed intermediate state.

Both alias maps are caller-owned frozen contracts for the existing four-event
fixture. Endpoint verification is unchanged: it makes no statement about an
intermediate representation. This diagnostic is not a fix to that verifier,
does not authenticate maps or provenance, and makes no general C^k claim.
"""
from dataclasses import replace
from logistream.core import gkr as g, gkr_replay as r
from reproduction.amc_finite_alias_map_dev import verify


def _mapping(rows):
    if (type(rows) is not tuple or len(rows)!=4
            or not all(type(x) is tuple and len(x)==2
                       and all(type(i) is str and i for i in x) for x in rows)):
        return None
    result=dict(rows)
    return result if len(result)==4 and len(set(result.values()))==4 else None


def _index(records, keys):
    if type(records) is not tuple or len(records)!=4 or any(
            type(x) not in (g.Fact,g.Retraction) or type(x.rid) is not str for x in records):
        return None
    result={x.rid:x for x in records}
    return result if result.keys()==keys else None


def verify_chain(source,pin,first_map,second_map,middle,final,queries):
    """Each map is externally fixed, never inferred from candidate rows."""
    a,b=_mapping(first_map),_mapping(second_map)
    if a is None or b is None or set(b.values())!=a.keys():
        return "UNKNOWN_CONTRACT",()
    first, original=verify(source,pin,first_map,middle,queries)
    if first!="READY":
        return ("FIRST_HOP_REJECTED" if first=="ORIGINAL" else "UNKNOWN_ORIGIN"),original
    m,f=_index(middle,a.keys()),_index(final,b.keys())
    if m is None or f is None:
        return "SECOND_HOP_REJECTED",original
    try:
        for key,x in f.items():
            named=replace(x,rid=b[key],target=b[x.target]) if type(x) is g.Retraction else replace(x,rid=b[key])
            if r._key(named)!=r._key(m[b[key]]):
                return "SECOND_HOP_REJECTED",original
    except (KeyError,ValueError,TypeError):
        return "SECOND_HOP_REJECTED",original
    composed=tuple((key,a[mid]) for key,mid in second_map)
    final_status,result=verify(source,pin,composed,final,queries)
    return ("BOTH_HOPS_VERIFIED" if final_status=="READY" else "ENDPOINT_REJECTED"),result
