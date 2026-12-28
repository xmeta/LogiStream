"""Development only: symbolic minimal supports for one fixed ground Horn query.

As in horn_delta, atoms are validated integers. Rules and the set of possible
input atoms are fixed at construction. No inference from untrusted cache data.
"""
from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import product

from reproduction.horn_budget_solver import Meter, Query, forward, make_index
from reproduction.horn_original_check import check_original


class Overflow(Exception):
    """Discard the entire speculative compilation."""


def _add(family, support, proof, width):
    if any(old <= support for old in family):
        return False
    for old in list(family):
        if support < old:
            del family[old]
    if len(family) >= width:
        raise Overflow("width")
    family[support] = proof
    return True


def _flatten(root):
    """Postorder a shared derivation DAG without recursive Python calls."""
    emitted = {}
    stack = [(root, False)]
    while stack:
        node, post = stack.pop()
        if node is None:
            continue
        rule, parents = node
        if rule in emitted:
            continue
        if post:
            emitted[rule] = None
        else:
            stack.append((node, True))
            stack.extend((p, False) for p in reversed(parents))
    return tuple(emitted)


def compile_supports(rules, goal, inputs, width, work, split=None):
    """Each entry maps a set of base atoms to a derivation DAG."""
    producers = defaultdict(list)
    for i, (head, _) in enumerate(rules):
        producers[head].append(i)
    # Traverse the structural cone even through currently true atoms.
    families = {}
    consumers = defaultdict(list)
    todo = [goal]
    pending = deque()
    while todo:
        h = todo.pop()
        if h in families:
            continue
        families[h] = {frozenset((h,)): None} if h in inputs else {}
        for i in producers[h]:
            if i != split:
                pending.append(i)
            for b in rules[i][1]:
                if i != split:
                    consumers[b].append(i)
                todo.append(b)
    queued = set(pending)
    while pending:
        i = pending.popleft()
        queued.remove(i)
        head, body = rules[i]
        if any(not families[b] for b in body):
            continue
        # product snapshots the factors, including self-recursive premises.
        for factors in product(*(families[b].items() for b in body)):
            work -= 1 + len(body)
            if work < 0:
                raise Overflow("work")
            support = frozenset().union(*(s for s, _ in factors))
            node = (i, tuple(proof for _, proof in factors))
            if _add(families[head], support, node, width):
                for j in consumers[head]:
                    if j not in queued:
                        queued.add(j)
                        pending.append(j)
    return families


def rebuild(q):
    """Complete forward closure up to the goal, with an original proof or cut."""
    meter = Meter(float("inf"))
    gen = forward(q, *make_index(q, meter), None, meter)
    while True:
        try:
            next(gen)
        except StopIteration as end:
            positive, cert = end.value
            return positive, tuple(cert) if positive else frozenset(cert)


@dataclass(frozen=True)
class Answer:
    version: int
    status: str
    certificate: tuple | frozenset | None
    check_ticks: int


def checked(q, version, positive, cert, cap):
    status, ticks = check_original(q, positive, cert, cap)
    if status == "INVALID":
        raise ValueError("invalid candidate")
    return Answer(version, status, None if status == "UNKNOWN" else cert, ticks)


class Session:
    """Serial, process-local proposals. Only checked revisions are published."""
    def __init__(self, rules, goal, inputs, facts, *, width=4, work=10000, factor=False, compact=False):
        if type(width) is not int or width < 1 or type(work) is not int or work < 0:
            raise ValueError("invalid compilation limits")
        self.rules = tuple((h, tuple(body)) for h, body in rules)
        self.goal = goal
        self.inputs = frozenset(inputs)
        self.facts = frozenset(facts)
        if not self.facts <= self.inputs:
            raise ValueError("undeclared input")
        self.version = 0
        self.fallback = None
        # A single terminal AND can be kept as a conjunction of complete
        # families. Never remove a goal rule that can feed back into the cone.
        self.split = None
        if factor:
            ids = [i for i, (h, _) in enumerate(self.rules) if h == goal]
            if (len(ids) == 1 and len(self.rules[ids[0]][1]) > 1
                    and all(goal not in body for _, body in self.rules)):
                self.split = ids[0]
        try:
            families = compile_supports(self.rules, goal, self.inputs, width, work, self.split)
        except Overflow as exc:
            self.fallback = str(exc)
            self.split = None
            families = {}
        self.supports = {a: tuple(f) for a, f in families.items()}
        # Index only the root or, when factored, each distinct immediate premise.
        self.reverse = defaultdict(list)
        heads = (goal,) if self.split is None else dict.fromkeys(self.rules[self.split][1])
        proofs, missing, groups = [], [], []
        for h in heads:
            start = len(proofs)
            for support, node in families.get(h, {}).items():
                for atom in support:
                    self.reverse[atom].append(len(proofs))
                proofs.append(_flatten(node))
                missing.append(len(support - self.facts))
            groups.append(range(start, len(proofs)))
        self.proofs, self.missing, self.groups = tuple(proofs), tuple(missing), tuple(groups)

        self.blockers = None
        if compact and not self.fallback:
            self.blockers = defaultdict(list)
            for h, body in self.rules:
                if h in families:
                    self.blockers[h].append(body)

    def _cut(self, facts):
        if self.blockers is None:
            return frozenset(a for a, family in self.supports.items()
                             if not any(s <= facts for s in family))
        # Close only one blocked premise per producer. In split mode the
        # unexpanded goal can never occur as a premise.
        todo = [self.goal]
        blocked = {self.goal}
        while todo:
            for body in self.blockers.get(todo.pop(), ()):
                for b in body:
                    if b in blocked:
                        break
                    if not any(s <= facts for s in self.supports[b]):
                        blocked.add(b)
                        todo.append(b)
                        break
                else:
                    raise ValueError("unblocked rule in proposed cut")
        return frozenset(blocked)

    def _candidate(self, missing):
        if self.split is None:
            return self.proofs[missing.index(0)] if 0 in missing else None
        ids = {}
        for group in self.groups:
            for i in group:
                if not missing[i]:
                    ids.update(dict.fromkeys(self.proofs[i]))
                    break
            else:
                return None
        return (*ids, self.split)

    def ask(self, edits, *, check_cap=10**9):
        """Apply a batch of toggles. An UNKNOWN revision must be retried."""
        if type(check_cap) is not int or check_cap < 0:
            raise ValueError("invalid check cap")
        # Consume caller code before taking the revision snapshot.
        edits = tuple(edits)
        facts = set(self.facts)
        missing = list(self.missing)
        for atom in edits:
            if type(atom) is not int or atom not in self.inputs:
                raise ValueError("undeclared input")
            change = 1 if atom in facts else -1
            facts.symmetric_difference_update((atom,))
            for i in self.reverse.get(atom, ()):
                missing[i] += change
        q = Query(frozenset(facts), self.rules, self.goal)
        if self.fallback:
            positive, cert = rebuild(q)
        elif self.goal in q.facts:
            positive, cert = True, ()
        elif (proof := self._candidate(missing)) is not None:
            positive, cert = True, proof
        else:
            positive = False
            cert = self._cut(q.facts)
        answer = checked(q, self.version + 1, positive, cert, check_cap)
        if answer.status != "UNKNOWN":
            self.facts, self.missing, self.version = q.facts, tuple(missing), answer.version
        return answer
