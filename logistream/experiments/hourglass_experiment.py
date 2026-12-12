"""Deterministic synthetic mechanism experiment; no external data or dependencies."""
import json, random, sys
from statistics import mean
from logistream.core.hourglass_core import Hourglass, Summary, Retainer, START,END,BARRIER,PAD

SEEDS=range(81000,81020)
WORKLOADS=('uniform','bursty','round_robin')
POLICIES={'direct':('direct',False,128),'fixed32_raw':('fixed',False,32),
          'fixed32_merge':('fixed',True,32),'fixed128_merge':('fixed',True,128),
          'semantic_merge':('semantic',True,128)}

def generate(seed, workload, n=512):
    rng=random.Random(seed); tokens=[]; events=[]; hot=0
    for i in range(n):
        if i%16==0: hot=rng.randrange(8)
        key=(rng.randrange(64) if workload=='uniform' else
             (hot if rng.random()<.85 else rng.randrange(64)) if workload=='bursty' else i%64)
        value=rng.randrange(255); pads=rng.randrange(0,21)
        tokens.extend([START,key,value]+[PAD]*pads+[END]); events.append((key,value))
        if (i+1)%32==0 or i+1==n: tokens.append(BARRIER)
    return tokens,events

def oracle(tokens):
    # Independent batch oracle: split by barrier then scan explicit end delimiters;
    # raw event lists, recomputed count/sum/last (no Summary.then).
    state={}; snapshots=[]; frame=[]
    for t in tokens:
        if t==BARRIER:
            assert not frame
            snapshots.append({k:Summary(len(v),sum(v),v[-1]) for k,v in state.items()})
        else:
            frame.append(t)
            if t==END:
                assert frame[0]==START and all(x==PAD for x in frame[3:-1])
                state.setdefault(frame[1],[]).append(frame[2]); frame=[]
    return snapshots

def run_batch(tokens):
    expected=oracle(tokens); results={}
    for name,(mode,merge,stride) in POLICIES.items():
        h=Hourglass(mode,cap=16,age=128,stride=stride,merge=merge); checks=0
        for t in tokens:
            s=h.feed(t)
            if s is not None:
                assert s==expected[checks],(name,checks); checks+=1
        assert checks==len(expected) and h.max_pending<=16 and h.max_lag<=128
        results[name]={k:getattr(h,k) for k in ('events','batches','records','max_pending','max_lag','merge_ops')}
        results[name]['barriers']=checks
        results[name]['accounted_work']=32*h.batches+8*h.records+h.merge_ops # illustrative not measured
    return results

def retained(tokens,events,budget,method):
    # Replay the input through an online retainer with exactly B encoded bytes.
    # The events parameter is not used by the retainer (reference only).
    r=Retainer(budget,method)
    for token in tokens: r.feed(token)
    assert len(r.data)==budget
    return r.read()

def main():
    rows=[]
    for w in WORKLOADS:
        for seed in SEEDS:
            tokens,events=generate(seed,w); truth=dict(events)
            mem={}
            for b in (8,16,32,64,128):
                mem[str(b)]={}
                for m in ('raw_suffix','event_suffix','lru','static_table'):
                    got=retained(tokens,events,b,m)
                    assert all(truth[k]==v for k,v in got.items())
                    if b>=64 and m=='static_table': assert got==truth
                    # Query distribution chosen independently of realized stream and retained state.
                    mem[str(b)][m]={'uniform_coverage':len(got)/64,
                        'hot_coverage':sum(.9/8 if k<8 else .1/56 for k in got),
                        'cold_coverage':sum(.1/8 if k<8 else .9/56 for k in got),
                        'tail_coverage':sum(1/8 for k in got if k>=56),
                        'answered_keys':sorted(got),'wrong':0}
            rows.append({'workload':w,'seed':seed,'tokens':len(tokens),'batch':run_batch(tokens),'memory':mem})
    agg={}
    for w in WORKLOADS:
        group=[r for r in rows if r['workload']==w]
        agg[w]={'tokens':mean(r['tokens'] for r in group),
                'batch':{p:{k:mean(r['batch'][p][k] for r in group) for k in group[0]['batch'][p]} for p in POLICIES},
                'memory':{b:{m:{k:mean(r['memory'][b][m][k] for r in group) for k in ('uniform_coverage','hot_coverage','cold_coverage','tail_coverage')} for m in group[0]['memory'][b]} for b in group[0]['memory']}}
    return {'environment':{'python':sys.version},'settings':{'seeds':list(SEEDS),'events':512,'cap':16,'age':128,'barrier_events':32,'budget_bytes':[8,16,32,64,128]},'aggregate':agg,'rows':rows}

if __name__=='__main__': print(json.dumps(main(),indent=2,sort_keys=True))
