"""Restricted reference semantics: explicit LF-delimited frames, immutable ground Horn snapshots.
Not a general Lojban parser, not a production trust boundary.
"""
from dataclasses import dataclass, InitVar, field
from functools import cached_property
from types import MappingProxyType
import hashlib, json, re
from itertools import product

TOKEN = re.compile(r'[a-z][a-z0-9_]*\Z')
ATOM = re.compile(r'([a-z][a-z0-9_]*)\(([a-z][a-z0-9_]*(?:,[a-z][a-z0-9_]*)*)\)\Z')
LOJBAN = re.compile(r'la \.([a-z][a-z0-9_]*)\. (se )?prami la \.([a-z][a-z0-9_]*)\.\Z')
ARITY = MappingProxyType({'prami': 2, 'parent': 2, 'ancestor': 2, 'likes': 2})

def atom(text):
    m = ATOM.fullmatch(text)
    if not m: raise ValueError('invalid atom')
    p, args = m[1], tuple(m[2].split(','))
    if ARITY.get(p) != len(args): raise ValueError('unknown predicate or arity')
    return (p, *args)

def canonical(text):
    m = LOJBAN.fullmatch(text)
    if m:
        a, swap, b = m.groups()
        return ('prami', b, a) if swap else ('prami', a, b)
    return atom(text)

def valid(a):
    return (type(a) is tuple and len(a)>0 and all(type(x) is str and TOKEN.fullmatch(x) for x in a)
            and ARITY.get(a[0]) == len(a)-1)

@dataclass(frozen=True, slots=True)
class PreparedRules:
    """A validated immutable tuple and its exact v1 JSON suffix."""
    rules: tuple
    suffix: bytes = field(init=False, repr=False)

    def __post_init__(self):
        Snapshot(0, frozenset(), self.rules)
        encoded = json.dumps(self.rules, separators=(',', ':'), ensure_ascii=True)
        object.__setattr__(self, 'suffix', (',' + encoded + ']').encode())


@dataclass(frozen=True)
class Snapshot:
    version: int
    facts: frozenset
    rules: tuple  # explicitly grounded rule instances: (head, body tuple)
    prepared: InitVar[PreparedRules | None] = None

    def __post_init__(self, prepared):
        if type(self.version) is not int or self.version < 0 or type(self.facts) is not frozenset or type(self.rules) is not tuple:
            raise ValueError('snapshot type')
        if not all(valid(a) for a in self.facts): raise ValueError('invalid fact')
        if type(prepared) is PreparedRules and self.rules is prepared.rules:
            object.__setattr__(self, '_suffix', prepared.suffix)
            return
        for rule in self.rules:
            if type(rule) is not tuple or len(rule)!=2: raise ValueError('rule must be immutable pair')
            h,b=rule
            if not valid(h) or type(b) is not tuple or not b or not all(valid(a) for a in b):
                raise ValueError('invalid rule')
    @cached_property
    def identity(self):
        fields = ['ground-horn-v1', sorted(ARITY.items()), self.version, sorted(self.facts)]
        suffix = getattr(self, '_suffix', None)
        if suffix is None:
            fields.append(self.rules)
        data = json.dumps(fields, separators=(',', ':'), ensure_ascii=True).encode()
        if suffix is None:
            return hashlib.sha256(data).hexdigest()
        digest = hashlib.sha256(data[:-1])
        digest.update(suffix)
        return digest.hexdigest()

class Compiler:
    """All events emitted only at LF. Invalid/overflow frame discarded through next LF."""
    def __init__(self, rules=(), limit=256):
        if type(limit) is not int or limit <= 0: raise ValueError('limit')
        self.snapshot = Snapshot(0, frozenset(), tuple(rules))
        self.buf = ''; self.dropping = False; self.limit = limit
    def feed(self, ch):
        if type(ch) is not str or len(ch)!=1: raise ValueError('one character required')
        if ch != '\n':
            if not self.dropping:
                if len(self.buf) == self.limit: self.buf=''; self.dropping=True
                else: self.buf += ch
            return None
        line, dropped = self.buf, self.dropping
        self.buf=''; self.dropping=False
        if dropped: return ('REJECT', 'overflow')
        try:
            op, text = line.split(' ',1)
            a = canonical(text)
            facts = self.snapshot.facts
            if op == 'ADD': facts = facts | {a}
            elif op == 'DEL' and a in facts: facts = facts - {a}
            else: raise ValueError('unknown operation or absent fact')
            self.snapshot = Snapshot(self.snapshot.version+1, frozenset(facts), self.snapshot.rules)
            return ('COMMIT',self.snapshot.identity)
        except ValueError:
            return ('REJECT','invalid frame')

def derive(snap):
    """Untrusted proposer: full forward chaining; produces ordered proof nodes."""
    nodes=[(a,-1,()) for a in sorted(snap.facts)]
    seen={a:i for i,(a,_,_) in enumerate(nodes)}
    while True:
        count=len(nodes)
        for i,(h,b) in enumerate(snap.rules):
            if h not in seen and all(a in seen for a in b):
                seen[h]=len(nodes); nodes.append((h,i,tuple(seen[a] for a in b)))
        if len(nodes)==count: return tuple(nodes),seen

def verify(snap, identity, query, nodes, max_nodes=10000):
    """Strict ground proof checker; all references must point backwards; root must be query."""
    if type(max_nodes) is not int or max_nodes<=0: return False
    if identity!=snap.identity or not valid(query) or type(nodes) is not tuple or not 0<len(nodes)<=max_nodes: return False
    checked=[]
    for node in nodes:
        if type(node) is not tuple or len(node)!=3: return False
        a,r,refs=node
        if not valid(a) or type(r) is not int or type(refs) is not tuple: return False
        if r==-1:
            if refs or a not in snap.facts: return False
        else:
            if not 0<=r<len(snap.rules): return False
            if any(type(i) is not int or not 0<=i<len(checked) for i in refs): return False
            h,b=snap.rules[r]
            if h!=a or tuple(checked[i] for i in refs)!=b: return False
        checked.append(a)
    return checked[-1]==query

def ancestor_rules(domain):
    return tuple([(('ancestor',a,b),(('parent',a,b),)) for a,b in product(domain,repeat=2)] +
                 [(('ancestor',a,c),(('parent',a,b),('ancestor',b,c))) for a,b,c in product(domain,repeat=3)])
