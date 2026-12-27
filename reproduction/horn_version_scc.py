"""Serial transactional SCC tables for validated, fixed positive ground Horn rules."""
from collections import defaultdict, deque
from dataclasses import dataclass
from heapq import heapify, heappop, heappush
from types import MappingProxyType

from reproduction.horn_budget_solver import Query
from reproduction.horn_cdph import checked


def components(nodes, edges, reverse):
    """Iterative Kosaraju, numbered from prerequisites to consumers."""
    order, seen = [], set()
    for root in sorted(nodes):
        stack = [(root, False)]
        while stack:
            x, post = stack.pop()
            if post:
                order.append(x)
            elif x not in seen:
                seen.add(x)
                stack.append((x, True))
                stack.extend((y, False) for y in edges.get(x, ()))
    index, groups = {}, []
    for root in reversed(order):
        if root in index:
            continue
        stack, group = [root], []
        while stack:
            x = stack.pop()
            if x not in index:
                index[x] = len(groups)
                group.append(x)
                stack.extend(reverse.get(x, ()))
        groups.append(tuple(group))
    return index, groups


@dataclass(frozen=True)
class Table:
    stamp: int
    proof: MappingProxyType  # atom -> original rule ID, or None for a fact


@dataclass(frozen=True)
class Snapshot:
    version: int
    facts: frozenset
    tables: tuple


class Session:
    def _omissions(self):
        return frozenset()

    def __init__(self, rules, inputs, *, full=False):
        self.rules = tuple((h, tuple(body)) for h, body in rules)
        self.inputs = frozenset(inputs)
        self.full = full
        omitted = self._omissions()
        nodes = set(self.inputs)
        edges, reverse = defaultdict(list), defaultdict(list)
        self.producers = defaultdict(list)
        for rid, (h, body) in enumerate(self.rules):
            nodes.add(h)
            if rid in omitted:
                nodes.update(body)
                continue
            self.producers[h].append(rid)
            for b in body:
                nodes.add(b)
                edges[b].append(h)
                reverse[h].append(b)
        self.index, self.groups = components(nodes, edges, reverse)
        self.down = {x: {self.index[h] for h in heads if self.index[h] != self.index[x]}
                     for x, heads in edges.items()}
        self.local = defaultdict(list)
        self.ids = [[] for _ in self.groups]
        for rid, (h, body) in enumerate(self.rules):
            if rid in omitted:
                continue
            k = self.index[h]
            self.ids[k].append(rid)
            for b in body:
                if self.index[b] == k:
                    self.local[b].append(rid)
        self.snapshot = Snapshot(0, frozenset(), ())
        self.visited = self.scanned = 0

    def _solve(self, k, facts, tables, stamp):
        # Never use yesterday's internal witnesses to seed today's cycle.
        proof = {x: None for x in self.groups[k] if x in facts}
        ready, need = deque(), {}
        for rid in self.ids[k]:
            h, body = self.rules[rid]
            if h in proof:
                continue
            count = 0
            for b in body:
                j = self.index[b]
                if j == k:
                    count += b not in proof
                elif b not in tables[j].proof:
                    break
            else:
                if count:
                    need[rid] = count
                else:
                    ready.append(rid)
        while ready:
            rid = ready.popleft()
            h = self.rules[rid][0]
            if h in proof:
                continue
            proof[h] = rid
            for i in self.local.get(h, ()):
                if i in need:
                    need[i] -= 1
                    if not need[i]:
                        ready.append(i)
        return Table(stamp, MappingProxyType(proof))

    def _candidate(self, tables, goal):
        def known(x):
            return x in tables[self.index[x]].proof
        if not known(goal):
            cut, stack = {goal}, [goal]
            while stack:
                for i in self.producers.get(stack.pop(), ()):
                    b = next(x for x in self.rules[i][1] if not known(x))
                    if b not in cut:
                        cut.add(b)
                        stack.append(b)
            return False, frozenset(cut)
        # Resolve external atoms against the staged tables, even if the
        # conclusion stayed true and its consumer reused an older table.
        ids, stack = {}, [(goal, False)]
        while stack:
            x, post = stack.pop()
            i = tables[self.index[x]].proof[x]
            if i is None or i in ids:
                continue
            if post:
                ids[i] = None
            else:
                stack.append((x, True))
                stack.extend((b, False) for b in self.rules[i][1])
        return True, tuple(ids)

    def ask(self, edits, goal, *, check_cap=10**9):
        delta = set()
        for x in edits:
            if type(x) is not int or x not in self.inputs:
                raise ValueError("undeclared input")
            delta.symmetric_difference_update((x,))
        if type(goal) is not int or goal not in self.index:
            raise ValueError("unknown goal")
        old = self.snapshot
        version = old.version + 1
        facts = old.facts ^ delta
        tables = list(old.tables) if old.version else [None] * len(self.groups)
        scheduled = (set(range(len(tables))) if self.full or not old.version
                     else {self.index[x] for x in delta})
        queue = list(scheduled)
        heapify(queue)
        scanned = 0
        while queue:
            k = heappop(queue)
            before = tables[k]
            tables[k] = self._solve(k, facts, tables, version)
            scanned += len(self.ids[k])
            if before is not None and not self.full:
                for x in before.proof.keys() ^ tables[k].proof.keys():
                    for j in self.down.get(x, ()):
                        if j not in scheduled:
                            scheduled.add(j)
                            heappush(queue, j)
        q = Query(facts, self.rules, goal)
        answer = checked(q, version, *self._candidate(tables, goal), check_cap)
        if answer.status != "UNKNOWN":
            self.snapshot = Snapshot(version, facts, tuple(tables))
        self.visited, self.scanned = len(scheduled), scanned
        return answer
