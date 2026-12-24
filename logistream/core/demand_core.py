"""Indexed finite ground Horn evaluation, with query-relevant slicing and checked proofs.
Not magic sets, no variable grounding optimizer. Index creation cost is explicit.
"""
from collections import defaultdict, deque
from logistream.core.semantic_core import verify, valid

class Index:
    def __init__(self,snap):
        self.snap=snap; self.identity=snap.identity
        self.head=defaultdict(list)
        for i,(h,b) in enumerate(snap.rules): self.head[h].append(i)
    def slice(self,q):
        atoms={q}; todo=[q]; selected=set(); visits=0
        while todo:
            a=todo.pop()
            for i in self.head.get(a,()):
                selected.add(i)
                for p in self.snap.rules[i][1]:
                    visits+=1
                    if p not in atoms: atoms.add(p); todo.append(p)
        return atoms,sorted(selected),visits
    def evaluate(self,q,mode='demand',max_rules=None,*,stop_after_proof=False):
        """Optionally stop forward visits after the first proof of this query.

        Slice, seed, and max_rules accounting still run as before. The
        forward_body_visits and fired counters report work actually done,
        not the work required to saturate when stopped early.
        """
        if not valid(q): raise ValueError('invalid query')
        s=self.snap
        if mode=='demand':
            atoms,ids,visits=self.slice(q)
            facts=sorted(a for a in atoms if a in s.facts)
        elif mode=='all':
            ids=list(range(len(s.rules))); visits=0; facts=sorted(s.facts)
        else: raise ValueError('mode')
        # This bounds forward rule evaluation only, not backward slicing or indexing.
        metrics=dict(selected_rules=len(ids),slice_body_visits=visits,seed_facts=len(facts),forward_body_visits=0,fired=0)
        if max_rules is not None and len(ids)>max_rules: return 'UNKNOWN',(),metrics
        wait=defaultdict(list); remaining={}; nodes=[]; seen={}; todo=deque()
        def add(a,i,refs):
            if a not in seen: seen[a]=len(nodes); nodes.append((a,i,refs)); todo.append(a)
        for a in facts: add(a,-1,())
        for i in ids:
            b=s.rules[i][1]; remaining[i]=len(b)
            for a in b: wait[a].append(i)
        while todo and not (stop_after_proof and q in seen):
            a=todo.popleft()
            for i in wait.get(a,()):
                metrics['forward_body_visits']+=1; remaining[i]-=1
                if remaining[i]==0:
                    h,b=s.rules[i]; metrics['fired']+=1; add(h,i,tuple(seen[p] for p in b))
                    if stop_after_proof and h==q: break
        if q not in seen: return 'NONDERIVED',(),metrics
        # Extract dependency DAG of query only, in topological order.
        keep={seen[q]}; todo=[seen[q]]
        while todo:
            for i in nodes[todo.pop()][2]:
                if i not in keep: keep.add(i); todo.append(i)
        ordered=sorted(keep); remap={i:j for j,i in enumerate(ordered)}
        proof=tuple((nodes[i][0],nodes[i][1],tuple(remap[j] for j in nodes[i][2])) for i in ordered)
        return 'PROVED',proof,metrics
    def checked(self,q,mode='demand',max_rules=None,*,stop_after_proof=False):
        if stop_after_proof:
            status,proof,metrics=self.evaluate(q,mode,max_rules,stop_after_proof=True)
        else:
            status,proof,metrics=self.evaluate(q,mode,max_rules)
        if status=='PROVED' and not verify(self.snap,self.identity,q,proof): return 'UNKNOWN',(),metrics
        # NONDERIVED is an evaluator report, not a verified negative proof.
        return status,proof,metrics
