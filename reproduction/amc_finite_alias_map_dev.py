"""Fixed four-event development proof. No generic normalization or omission."""
from dataclasses import replace
from datetime import date
from logistream.core import gkr as g, gkr_replay as r

def verify(original,pin,mapping,rows,queries):
    if original is None or mapping is None:
        return "UNKNOWN", ()
    d,e=date(2026,1,1),date(2026,1,2)
    fixed=tuple(g.Query("synthetic","response_b",d,t,g.Context("UTC")) for t in (d,e))
    if r._key(queries)!=r._key(fixed):
        return "UNKNOWN", ()
    before=tuple(r.bind(original,pin,q,20) for q in queries)
    if any(x is None for x in before):
        return "UNKNOWN", ()
    raw=tuple(original.log)
    if (tuple(row.rid for row in raw)!=("kept","contra","contra-copy","withdraw")
        or tuple(len(item) for item in mapping)!=(2,2,2,2)):
        return "UNKNOWN", ()
    dec=dict(mapping)
    if len(dec)!=4 or set(dec.values())!={row.rid for row in raw}:
        return "UNKNOWN", ()
    # This map is absolute and trusted. Do not learn aliases or roots from a candidate.
    try:
        if len(rows)!=4 or {x.rid for x in rows}!=set(dec):
            return "ORIGINAL",tuple(b.result for b in before)
        recovered={}
        for row in rows:
            dest=dec[row.rid]
            if type(row) is g.Retraction:
                item=replace(row,rid=dest,target=dec[row.target])
            elif type(row) is g.Fact:
                item=replace(row,rid=dest)
            else:
                return "ORIGINAL",tuple(b.result for b in before)
            recovered[dest]=item
        if any(r._key(recovered[x.rid])!=r._key(x) for x in raw):
            return "ORIGINAL",tuple(b.result for b in before)
        fresh=g.Store()
        for x in raw:
            fresh.append(recovered[x.rid])
        result=tuple(g.evaluate(fresh,q,20) for q in queries)
    except (KeyError,ValueError,TypeError):
        return "ORIGINAL",tuple(b.result for b in before)
    expected=tuple(b.result for b in before)
    return ("READY",result) if result==expected else ("ORIGINAL",expected)
