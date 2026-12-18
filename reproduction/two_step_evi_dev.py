"""Exact synthetic #75 two-paid-report policies; no observation or tool calls."""
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction as F
from itertools import permutations, product

ORDER=("D","A","B")
COST={"A":2,"B":1,"D":2}
RATES=(F(0),F(1,2),F(3,4))
MISSING="missing"
HOLD="hold"


@dataclass(frozen=True)
class Policy:
    action: str | int
    branches: tuple = ()


@dataclass(frozen=True)
class Metrics:
    error: F
    abstain: F
    debit: F
    paid_missing: F
    max_debit: int

    @property
    def loss(self):
        return 20*self.error+6*self.abstain+self.debit


def _params(cap,allowed):
    if (type(cap) is not int or not 0<=cap<=3 or type(allowed) is not tuple
            or not all(type(x) is str and x in ORDER for x in allowed)
            or len(set(allowed))!=len(allowed)):
        raise ValueError("expected declared availability and integer debit cap 0..3")


def law(link,q):
    if type(link) is not str or link not in ("linked","broken") or type(q) is not F or not 0<=q<=1:
        raise ValueError("expected known branch and exact missing probability")
    mass=defaultdict(F)
    for y,k,clear,z,miss,d in product(range(2),repeat=6):
        p=(F(1,8)*(F(1,4) if clear else F(3,4))*(q if miss else 1-q)
           *(F(17,20) if d==y else F(3,20)))
        if p:
            a=("C" if clear else "K")+str(y if clear else k)
            b=MISSING if miss else str((y^k) if link=="linked" else z)
            mass[y,a,b,str(d)]+=p
    assert sum(mass.values())==1
    return tuple(mass.items())


def view(world,channel):
    return world[{"A":1,"B":2,"D":3}[channel]]


def marginal(worlds,channels):
    p=defaultdict(F)
    for w,m in worlds:
        p[tuple(view(w,c) for c in channels)]+=m
    return dict(p)


def schedules(cap,allowed=ORDER):
    _params(cap,allowed)
    return tuple(o for n in (0,1,2) for o in permutations((x for x in ORDER if x in allowed),n)
                 if sum(COST[c] for c in o)<=cap)


def _terminal(worlds):
    weights=[sum(p for w,p in worlds if w[0]==i) for i in (0,1)]
    total=sum(weights)
    return min(((6*total,Policy(HOLD)),(20*weights[1],Policy(0)),
                (20*weights[0],Policy(1))),key=lambda v:v[0])


def optimize(worlds,cap,allowed=ORDER,*,fixed=None,early_stop=True):
    """Known-law optimizer, with a fixed order or fully contingent acquisition."""
    _params(cap,allowed)
    if type(early_stop) is not bool or (fixed is not None and
            (type(fixed) is not tuple or fixed not in schedules(cap,allowed))):
        raise ValueError("invalid fixed schedule")
    def visit(rows,left,available,next_order,depth):
        stop=_terminal(rows)
        if not depth:
            return stop
        choices=(stop,) if early_stop or not next_order else ()
        channels=available if next_order is None else next_order[:1]
        for c in channels:
            cost=COST[c]
            if cost>left:
                continue
            groups=defaultdict(list)
            for w,p in rows:
                groups[view(w,c)].append((w,p))
            branches=[]
            loss=cost*sum(p for _,p in rows)
            for outcome,group in sorted(groups.items()):
                r,child=visit(group,left-cost,tuple(a for a in available if a!=c),
                              None if next_order is None else next_order[1:],depth-1)
                branches.append((outcome,child))
                loss+=r
            choices+=((loss,Policy(c,tuple(branches))),)
        return min(choices,key=lambda v:v[0])
    return visit(worlds,cap,tuple(c for c in ORDER if c in allowed),fixed,2)


def evaluate(worlds,policy,cap,allowed=ORDER):
    """Evaluate a declared control on a trusted normalized fixture from law().

    Arbitrary, empty, or untrusted distributions are not validated. An
    undeclared sparse observation branch holds after the acquisition debit.
    """
    _params(cap,allowed)
    def check(node,seen,paid):
        if type(node) is not Policy or type(node.branches) is not tuple:
            raise ValueError("invalid policy node")
        a=node.action
        if ((type(a) is int and a in (0,1)) or (type(a) is str and a==HOLD)):
            if node.branches:
                raise ValueError("decision has reports")
            return
        if (type(a) is not str or a not in allowed or a in seen or len(seen)>=2 or paid+COST[a]>cap
                or not node.branches):
            raise ValueError("unsupported policy debit or action")
        keys=set()
        outcomes={"A":{"C0","C1","K0","K1"},"B":{"0","1",MISSING},"D":{"0","1"}}[a]
        for b in node.branches:
            if (type(b) is not tuple or len(b)!=2 or type(b[0]) is not str or
                    b[0] not in outcomes or b[0] in keys):
                raise ValueError("malformed report branch")
            keys.add(b[0])
            check(b[1],seen+(a,),paid+COST[a])
    check(policy,(),0)
    error=abstain=debit=missing=F(0)
    maximum=0
    for w,p in worlds:
        n=policy
        spent=0
        while type(n.action) is str and n.action!=HOLD:
            c=n.action
            spent+=COST[c]
            v=view(w,c)
            missing+=p*(v==MISSING)
            # Undeclared observations under stress abstain after charging.
            n=dict(n.branches).get(v,Policy(HOLD))
        if n.action==HOLD:
            abstain+=p
        else:
            error+=p*(n.action!=w[0])
        debit+=p*spent
        maximum=max(maximum,spent)
    return Metrics(error,abstain,debit,missing,maximum)


def best_fixed(worlds,cap,allowed=ORDER,*,early_stop):
    return min((optimize(worlds,cap,allowed,fixed=o,early_stop=early_stop)
                for o in schedules(cap,allowed)),key=lambda v:v[0])
