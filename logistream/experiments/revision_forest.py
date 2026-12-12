"""Synthetic single-writer experiment. Inputs are trusted integer tuples."""
from collections import defaultdict, deque
from dataclasses import dataclass
from hashlib import sha256
import json


@dataclass(frozen=True)
class Evidence:
    tip: bytes
    query: tuple
    path: tuple  # active record numbers, empty if no support
    objection: int | None


def explore(out, root):
    # Root is initially *not* discovered. A return edge certifies a cycle.
    parent = {}
    queue = deque([root])
    while queue:
        x = queue.popleft()
        for y in out.get(x, ()):
            if y not in parent:
                parent[y] = x
                if y != root:
                    queue.append(y)
    return parent


class Memory:
    """Slot -> latest record. Assertions are (is_objection, source, target)."""
    def __init__(self, route):
        if route not in ("fresh", "flush", "retain"):
            raise ValueError(route)
        self.route = route
        self.tip = bytes(32)
        self.history = []
        self.active = {}
        self.support = defaultdict(dict)
        self.out = defaultdict(set)
        self.trees = {}
        self.builds = 0

    def _change(self, x, y, insert):
        if insert:
            self.out[x].add(y)
        else:
            self.out[x].remove(y)
            if not self.out[x]:
                del self.out[x]
        if self.route == "retain":
            for root, tree in list(self.trees.items()):
                if insert:
                    invalid = (x == root or x in tree) and y not in tree
                else:
                    invalid = tree.get(y) == x
                if invalid:
                    del self.trees[root]

    def update(self, slot, assertion):
        data = json.dumps((slot, assertion), separators=(",", ":")).encode()
        self.history.append(data)
        self.tip = sha256(self.tip + data).digest()
        if self.route == "flush":
            self.trees.clear()
        if slot in self.active:
            old, record = self.active.pop(slot)
            del self.support[old][record]
            if not self.support[old]:
                del self.support[old]
                if not old[0]:
                    self._change(*old[1:], False)
        if assertion is not None:
            record = len(self.history)
            self.active[slot] = assertion, record
            if not assertion[0] and assertion not in self.support:
                self._change(*assertion[1:], True)
            self.support[assertion][record] = slot

    def ask(self, root, target):
        tree = self.trees.get(root)
        if tree is None:
            tree = explore(self.out, root)
            self.builds += 1
            if self.route != "fresh":
                self.trees[root] = tree
        path = []
        y = target
        if y in tree:
            while True:
                x = tree[y]
                path.append(next(iter(self.support[False, x, y])))
                if x == root:
                    break
                y = x
        negative = self.support.get((True, root, target), {})
        return Evidence(self.tip, (root, target), tuple(reversed(path)),
                        next(iter(negative), None))

    def check_evidence(self, answer, query):
        """Check supplied witnesses only. Does not certify missing support."""
        if answer.tip != self.tip or answer.query != query:
            return False
        x, target = query
        for record in answer.path:
            if type(record) is not int or not 1 <= record <= len(self.history):
                return False
            slot, fact = json.loads(self.history[record - 1])
            if (not fact or fact[0] or fact[1] != x or
                    self.active.get(slot) != (tuple(fact), record)):
                return False
            x = fact[2]
        if answer.path and x != target:
            return False
        n = answer.objection
        if n is None:
            return True
        if type(n) is not int or not 1 <= n <= len(self.history):
            return False
        slot, fact = json.loads(self.history[n - 1])
        return (fact == [True, *query] and
                self.active.get(slot) == (tuple(fact), n))
