"""Compare indexed forward evaluation with conservative backward relevance on synthetic ground programs."""
import json, random
from logistream.core.semantic_core import Snapshot, ancestor_rules, derive, verify
from logistream.core.demand_core import Index

def main():
    exhaustive=0
    dom=('a','b','c'); edges=[(a,b) for a in dom for b in dom]; rules=ancestor_rules(dom)
    for mask in range(512):
        s=Snapshot(mask,frozenset(('parent',a,b) for i,(a,b) in enumerate(edges) if mask>>i&1),rules)
        ix=Index(s); _,seen=derive(s)
        for a,b in edges:
            q=('ancestor',a,b); status,proof,_=ix.checked(q)
            assert (status=='PROVED')==(q in seen); assert status!='UNKNOWN'; exhaustive+=1
    rows=[]
    for seed in range(20):
        rng=random.Random(seed+8000)
        for components in (1,4,16):
            # Separate components at schema level, not just absent facts. Rules explicitly grounded.
            domains=[tuple(f'c{c}n{i}' for i in range(6)) for c in range(components)]
            rules=tuple(r for d in domains for r in ancestor_rules(d))
            facts=frozenset(('parent',a,b) for d in domains for a in d for b in d if rng.random()<.25)
            s=Snapshot(seed,facts,rules); ix=Index(s)
            adj={a:[] for d in domains for a in d}
            for _,a,b in sorted(facts): adj[a].append(b)
            for qi in range(8):
                a,b=rng.choices(domains[qi%components],k=2); q=('ancestor',a,b)
                reachable=set(); todo=list(adj[a]); bfs_edge_visits=len(todo)
                while todo:
                    x=todo.pop()
                    if x not in reachable: reachable.add(x); todo.extend(adj[x]); bfs_edge_visits+=len(adj[x])
                for mode in ('all','demand'):
                    status,proof,m=ix.checked(q,mode); assert (status=='PROVED')==(b in reachable) and status!='UNKNOWN'
                    rows.append(dict(seed=seed,components=components,query=qi,mode=mode,total_rules=len(rules),proved=status=='PROVED',proof_nodes=len(proof),bfs_edge_visits=bfs_edge_visits,**m))
    # Cyclic support without facts, duplicate premises, alternate proof, deletion/stale version and budget.
    a=('likes','a','b'); b=('likes','b','c'); c=('likes','c','a')
    r=((a,(b,)),(b,(a,)),(c,(a,a)),(c,(b,)))
    s=Snapshot(0,frozenset(),r); assert Index(s).checked(c)[0]=='NONDERIVED'
    s=Snapshot(1,frozenset({a}),r); ix=Index(s); status,proof,_=ix.checked(c); assert status=='PROVED'
    assert ix.checked(c,max_rules=0)[0]=='UNKNOWN'
    newer=Snapshot(2,frozenset(),r); assert not verify(newer,ix.identity,c,proof); assert Index(newer).checked(c)[0]=='NONDERIVED'
    summary=[]
    for n in (1,4,16):
        for mode in ('all','demand'):
            rs=[r for r in rows if r['components']==n and r['mode']==mode]; count=len(rs)
            summary.append(dict(components=n,mode=mode,queries=count,**{k:sum(r[k] for r in rs)/count for k in ('total_rules','selected_rules','slice_body_visits','forward_body_visits','seed_facts','proof_nodes','proved','bfs_edge_visits')}))
    print(json.dumps(dict(exhaustive_queries=exhaustive,additional_checks='PASS',rows=rows,summary=summary),indent=2))
if __name__=='__main__': main()
