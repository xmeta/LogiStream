"""Matched-work instrumentation for finite propositional, definite Horn queries."""
import collections, math
from dataclasses import dataclass
from itertools import chain
@dataclass(frozen=True)
class Query:
    facts: frozenset
    rules: tuple  # (head, tuple(premises))
    goal: int

def oracle(q):
    reached=set(q.facts)
    while True:
        fresh={h for h,bs in q.rules if all(b in reached for b in bs)} - reached
        if not fresh: return q.goal in reached
        reached |= fresh

class Stop(Exception): pass
class Cycle(Exception): pass
class DepthLimit(Exception): pass

# The recursive prototype admits at most 128 active unresolved atoms.
# Exceeding this bound is an abstention, never a proof of a cycle or of absence.
MAX_GOAL_DEPTH = 128

class Meter:
    def __init__(self, cap):
        self.cap=cap
        self.costs=dict(index=0, slice=0, search=0, check=0)
        self.used=0
        self.phase="index"
    def tick(self):
        if self.used >= self.cap: raise Stop
        self.costs[self.phase]+=1
        self.used+=1

def _prepare_index(q,m,*,build_forward):
    producers=collections.defaultdict(list)
    consumers=collections.defaultdict(list) if build_forward else None
    empty=[] if build_forward else None
    for i,(h,bs) in enumerate(q.rules):
        m.tick()
        producers[h].append(i)
        if not build_forward: continue
        if not bs: empty.append(i)
        for b in bs:
            m.tick()
            consumers[b].append(i)
    return producers,consumers,empty

def make_index(q,m):
    return _prepare_index(q,m,build_forward=True)

def cone(q,producers,m):
    todo=[q.goal]; seen={q.goal}
    while todo:
        m.tick()
        h=todo.pop()
        if h in q.facts: continue
        for i in producers.get(h,()):
            m.tick()
            for atom in q.rules[i][1]:
                m.tick()
                if atom not in seen: seen.add(atom); todo.append(atom)
    return seen

def forward(q,producers,consumers,empty,allowed,m):
    """Yield once per queue pop to permit a real shared prefix."""
    known={}; counts={}; todo=collections.deque()
    for f in sorted(q.facts):
        m.tick()
        if allowed is None or f in allowed:
            known[f]=None
            todo.append(f)
    for i in empty:
        m.tick()
        h=q.rules[i][0]
        if (allowed is None or h in allowed) and h not in known:
            known[h]=i
            todo.append(h)
    while todo and q.goal not in known:
        m.tick()
        node=todo.popleft()
        for i in consumers.get(node,()):
            m.tick()
            h,bs=q.rules[i]
            if h in known or (allowed is not None and h not in allowed): continue
            counts[i]=counts.get(i,0)+1
            if counts[i]==len(bs):
                known[h]=i
                todo.append(h)
        yield None
    if q.goal not in known:
        # Only export one missing body atom per rule, not every irrelevant atom.
        blocked={q.goal}
        todo=[q.goal]
        while todo:
            m.tick()
            h=todo.pop()
            for i in producers.get(h,()):
                m.tick()
                for b in q.rules[i][1]:
                    m.tick()
                    if b not in known:
                        if b not in blocked:
                            blocked.add(b)
                            todo.append(b)
                        break
                else:
                    raise RuntimeError("incomplete closure")
        return False, blocked
    # Export just the actual goal derivation, not unrelated fired rules.
    proof=[]; done=set(); stack=[(q.goal,False)]
    while stack:
        m.tick()
        h,post=stack.pop()
        if h in done or known[h] is None: continue
        i=known[h]
        if post:
            proof.append(i)
            done.add(h)
        else:
            stack.append((h,True))
            for b in q.rules[i][1]:
                m.tick()
                stack.append((b,False))
    return True, proof

def alternatives(q, indices, m, short_first):
    """Stable partition by local check cost. Charge even unused candidates."""
    if not short_first:
        return indices
    cheap, rest = [], []
    for i in indices:
        m.tick()
        (cheap if len(q.rules[i][1]) <= 1 else rest).append(i)
    return chain(cheap, rest)


def suspended(q, producers, m, short_first):
    """Resume each rule at its first unresolved premise, within one query."""
    return _suspended(q, producers, m, short_first, None)


def _suspended(q, producers, m, short_first, checked_order, *, checkpoint=None):
    """Private seam for an already-vetted, complete per-head ordering."""
    requested = set()
    proven = set()
    proof = []
    waiting = collections.defaultdict(list)
    # A frame holds a rule and the first premise still to inspect.
    pending = collections.deque()
    blocked_on = {} if checkpoint is not None else None

    def request(atom):
        if atom in requested:
            return
        requested.add(atom)
        ids = producers.get(atom, ())
        if checked_order is None:
            ordered = alternatives(q, ids, m, short_first)
        else:
            # A nonempty producer bucket cannot silently disappear from a plan.
            ordered = checked_order[atom] if ids else ()
        for i in ordered:
            m.tick()
            pending.append((i, 0))

    m.tick()
    if q.goal in q.facts:
        return True, proof
    request(q.goal)
    while pending:
        if checkpoint is not None:
            cut = checkpoint(q, producers, proven, blocked_on, m)
            if cut is not None:
                return False, cut
        m.tick()
        i, start = pending.popleft()
        if blocked_on is not None and i in blocked_on:
            m.tick()
            del blocked_on[i]
        head, body = q.rules[i]
        if head in proven:
            continue
        for pos in range(start, len(body)):
            m.tick()
            atom = body[pos]
            if atom not in q.facts and atom not in proven:
                waiting[atom].append((i, pos + 1))
                if blocked_on is not None:
                    m.tick()
                    blocked_on[i] = atom
                request(atom)
                break
        else:
            proven.add(head)
            proof.append(i)
            if head == q.goal:
                return True, proof
            for frame in waiting.pop(head, ()):
                m.tick()
                pending.append(frame)

    # At quiescence every producer of an unresolved atom is waiting
    # on another unresolved atom. Only now is this set a candidate cut.
    blocked = set()
    for atom in requested:
        m.tick()
        if atom not in proven:
            blocked.add(atom)
    return False, blocked


def goal_cut(q,producers,m,short_first=False):
    """Tabled goal-directed control. Do not infer a negative from a cyclic call."""
    solved={}; stack=set(); proof=[]
    def visit(h):
        m.tick()
        if h in q.facts: return True
        if h in solved: return solved[h]
        if h in stack: raise Cycle
        if len(stack) >= MAX_GOAL_DEPTH: raise DepthLimit
        stack.add(h)
        for i in alternatives(q, producers.get(h, ()), m, short_first):
            m.tick()
            if all(visit(b) for b in q.rules[i][1]):
                solved[h]=True
                proof.append(i)
                stack.remove(h)
                return True
        stack.remove(h)
        solved[h]=False
        return False
    if visit(q.goal): return True,proof
    blocked=set()
    for h,yes in solved.items():
        m.tick()
        if not yes: blocked.add(h)
    return False,blocked

def verify(q,producers,positive,certificate,m):
    """A positive needs an ordered derivation; a negative needs an inductive cut."""
    m.tick()
    if positive:
        reached=set()
        for i in certificate:
            m.tick()
            if type(i) is not int or not 0<=i<len(q.rules): return False
            h,bs=q.rules[i]
            for b in bs:
                m.tick()
                if b not in reached and b not in q.facts: return False
            reached.add(h)
        return q.goal in reached or q.goal in q.facts
    if q.goal not in certificate: return False
    for h in certificate:
        m.tick()
        if h in q.facts: return False
        for i in producers.get(h,()):
            m.tick()
            for b in q.rules[i][1]:
                m.tick()
                if b in certificate: break
            else: return False
    return True

def run(q,route,cap,divisor=3,*,short_first=False,producer_only=False,with_certificate=False):
    """Opt-in producer-only preparation is a work-count control for suspended.

    ``with_certificate=True`` adds the checked certificate (an ordered rule-ID list for
    VERIFIED, a set of atoms for NONDERIVED, None otherwise) as ``certificate``."""
    if route not in ("indexed","slice_resume","slice_restart","goal_cut","slice_goal_cut","goal_cut_or_indexed","suspended"):
        raise ValueError("unknown route")
    if short_first and route not in ("goal_cut_or_indexed", "suspended"):
        raise ValueError("short_first requires a supported goal route")
    if type(producer_only) is not bool or (producer_only and route != "suspended"):
        raise ValueError("producer_only requires the suspended route and a boolean option")
    m=Meter(cap)
    action="none"; reason=""; status="UNKNOWN"; prefix=0; checked_cert=None
    try:
        if producer_only:
            # All original heads/rule IDs remain searchable and checkable.
            prod,cons,empty=_prepare_index(q,m,build_forward=False)
        else:
            prod,cons,empty=make_index(q,m)
        allowed=None
        if route.startswith("slice"):
            m.phase="slice"
            allowed=cone(q,prod,m)
        m.phase="search"
        if route == "suspended":
            yes,cert=suspended(q,prod,m,short_first)
        elif route in ("goal_cut", "goal_cut_or_indexed"):
            try:
                yes,cert=goal_cut(q,prod,m,short_first)
            except Cycle:
                if route=="goal_cut": raise
                # Reuse the index, not partial judgments. Previously metered work stays charged.
                action="cycle_restart"
                gen=forward(q,prod,cons,empty,None,m)
                while True:
                    try: next(gen)
                    except StopIteration as done:
                        yes,cert=done.value
                        break
        else:
            gen=forward(q,prod,cons,empty,allowed,m)
            if allowed is not None:
                limit=(cap-m.used)//divisor
                initial=m.used
                while m.used-initial < limit:
                    try: next(gen)
                    except StopIteration as done:
                        yes,cert=done.value
                        break
                else:
                    prefix=m.used-initial
                    action=route.split("_",1)[1]
                    if action=="restart": gen=forward(q,prod,cons,empty,None,m)
                    if action=="goal_cut": yes,cert=goal_cut(q,prod,m)
                if action=="none": prefix=m.used-initial
            if allowed is None or action not in ("none","goal_cut"):
                while True:
                    try: next(gen)
                    except StopIteration as done:
                        yes,cert=done.value
                        break
        m.phase="check"
        if not verify(q,prod,yes,cert,m): raise RuntimeError("invalid certificate")
        status="VERIFIED" if yes else "NONDERIVED"
        checked_cert=cert
    except Stop:
        reason=m.phase
    except Cycle:
        reason="unsupported_cycle"
    except (DepthLimit, RecursionError):
        # A host may also have less interpreter stack than the explicit bound.
        reason="unsupported_depth"
    out=dict(status=status,used=m.used,**m.costs,stop=reason,action=action,prefix=prefix)
    if with_certificate: out["certificate"]=checked_cert
    return out

def percentile(xs,p):
    return sorted(xs)[math.ceil(len(xs)*p)-1]
