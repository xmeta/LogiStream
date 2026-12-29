"""Ordinary symbolic routes and a route-independent verifier for #588.

Protocol: docs/symbolic-frontier-protocol.md. These are comparators, not
candidates for the default path. Every route keeps the same trusted ledger
(history, tip, live records) as revision_forest.Memory, so evidence binds to
the same tip and record numbers. Only reachability is computed differently.

Routes with ``proofs=False`` answer whether the target is reachable and name
an objection, without a path. They are references for the cost of proofs and
are never checked. Routes with ``proofs=True`` return any valid path; their
answers are accepted or rejected by CommonVerifier, never by the producer.
"""
from collections import deque
from dataclasses import dataclass
import json
import sqlite3

from logistream.experiments.indexed_memory import IndexedMemory
from logistream.experiments.revision_forest import Evidence


@dataclass(frozen=True)
class Verdict:
    """Unchecked answer of a route without proofs."""
    tip: bytes
    query: tuple
    reachable: bool
    objection: int | None


def _reach(out, root, target):
    """Breadth-first parents up to target. Root is not discovered at first,
    so (x, x) is reachable only through a cycle of positive length."""
    parent = {}
    queue = deque([root])
    while queue:
        x = queue.popleft()
        for y in out.get(x, ()):
            if y not in parent:
                parent[y] = x
                if y == target:
                    return parent
                if y != root:
                    queue.append(y)
    return None


class _Route(IndexedMemory):
    """Shared ledger. Subclasses decide reachability and the hop sequence."""

    def __init__(self, *, proofs=True):
        super().__init__()
        self.proofs = proofs

    def _record(self, x, y):
        return next(iter(self.support[False, x, y]))

    def _objection(self, query):
        return next(iter(self.support.get((True, *query), ())), None)

    def _hops(self, root, target):
        """Nodes after root along one path, or None if unreachable."""
        raise NotImplementedError

    def _reachable(self, root, target):
        return self._hops(root, target) is not None

    def ask(self, root, target):
        query = root, target
        objection = self._objection(query)
        if not self.proofs:
            return Verdict(self.tip, query, self._reachable(root, target), objection)
        hops = self._hops(root, target)
        path, x = [], root
        for y in hops or ():
            path.append(self._record(x, y))
            x = y
        return Evidence(self.tip, query, tuple(path), objection)


class SearchRoute(_Route):
    """B1: early-stopping breadth-first search on the adjacency sets."""

    def _hops(self, root, target):
        parent = _reach(self.out, root, target)
        if parent is None:
            return None
        hops, y = [target], target
        while parent[y] != root:
            y = parent[y]
            hops.append(y)
        return hops[::-1]


class SQLiteRoute(_Route):
    """B2: recursive common table expression over a table of live edges.

    The depth column bounds the recursion on cyclic graphs. A path is read
    back by walking from the target to a predecessor one level shallower.
    """

    def __init__(self, path=":memory:", *, proofs=True):
        super().__init__(proofs=proofs)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS e(x INTEGER, y INTEGER,"
                        " PRIMARY KEY (x, y)) WITHOUT ROWID")
        self.db.execute("CREATE INDEX IF NOT EXISTS e_y ON e(y, x)")
        self.db.execute("DELETE FROM e")
        self.edges = 0

    def _change(self, x, y, insert):
        super()._change(x, y, insert)
        if insert:
            self.db.execute("INSERT INTO e VALUES (?, ?)", (x, y))
            self.edges += 1
        else:
            self.db.execute("DELETE FROM e WHERE x = ? AND y = ?", (x, y))
            self.edges -= 1

    _LEVELS = ("WITH RECURSIVE r(v, d) AS (SELECT y, 1 FROM e WHERE x = ?"
               " UNION SELECT e.y, r.d + 1 FROM r JOIN e ON e.x = r.v WHERE r.d < ?)"
               " SELECT v, d FROM r")

    def _levels(self, root):
        levels = {}
        for v, d in self.db.execute(self._LEVELS, (root, max(self.edges, 1))):
            levels.setdefault(v, set()).add(d)
        return levels

    def _reachable(self, root, target):
        row = self.db.execute(
            "WITH RECURSIVE r(v) AS (SELECT y FROM e WHERE x = ?"
            " UNION SELECT e.y FROM r JOIN e ON e.x = r.v)"
            " SELECT 1 FROM r WHERE v = ? LIMIT 1", (root, target)).fetchone()
        return row is not None

    def _hops(self, root, target):
        levels = self._levels(root)
        if target not in levels:
            return None
        hops, y, d = [target], target, min(levels[target])
        while d > 1:
            for (x,) in self.db.execute("SELECT x FROM e WHERE y = ?", (y,)):
                if d - 1 in levels.get(x, ()):
                    break
            else:
                raise AssertionError("broken level")
            hops.append(x)
            y, d = x, d - 1
        return hops[::-1]

    def close(self):
        self.db.close()


class ClosureRoute(_Route):
    """B3: transitive closure kept for every node. Each row is a breadth-first
    parent map of everything the node reaches. A change at edge (x, y) marks
    the rows of every node that reached x before or after the change. Before
    the next answer all marked rows are rebuilt, so the whole closure is
    current at every version. Until the first answer every row is marked,
    which builds the initial closure once instead of after every record."""

    def __init__(self, *, proofs=True):
        super().__init__(proofs=proofs)
        self.inward = {}
        self.rows = {}
        self.stale = set()
        self.everything = True
        self.rebuilt = 0

    def _ancestors(self, x):
        seen, todo = {x}, [x]
        while todo:
            v = todo.pop()
            for u in self.inward.get(v, ()):
                if u not in seen:
                    seen.add(u)
                    todo.append(u)
        return seen

    def _row(self, root):
        parent = {}
        queue = deque([root])
        while queue:
            v = queue.popleft()
            for y in self.out.get(v, ()):
                if y not in parent:
                    parent[y] = v
                    if y != root:
                        queue.append(y)
        return parent if self.proofs else frozenset(parent)

    def _change(self, x, y, insert):
        if not self.everything:
            self.stale |= self._ancestors(x)
        super()._change(x, y, insert)
        if insert:
            self.inward.setdefault(y, set()).add(x)
        else:
            self.inward[y].discard(x)
            if not self.inward[y]:
                del self.inward[y]
        if not self.everything:
            self.stale |= self._ancestors(x)

    def _refresh(self):
        if self.everything:
            self.rows.clear()
            stale, self.everything = list(self.out), False
        else:
            stale = self.stale
        for root in stale:
            if root in self.out:
                self.rows[root] = self._row(root)
                self.rebuilt += 1
            else:
                self.rows.pop(root, None)
        self.stale = set()

    def _parents(self, root):
        if self.everything or self.stale:
            self._refresh()
        return self.rows.get(root, ())

    def _reachable(self, root, target):
        return target in self._parents(root)

    def _hops(self, root, target):
        parent = self._parents(root)
        if target not in parent:
            return None
        hops, y = [target], target
        while parent[y] != root:
            y = parent[y]
            hops.append(y)
        return hops[::-1]


class CommonVerifier:
    """Trusted side for routes whose evidence is not canonical.

    Reads only the pinned raw history. Accepts a path if every record is live
    and the records chain from root to target. Accepts an empty path only if
    its own search finds the target unreachable, and a missing objection only
    if no live objection matches the query. Same interface as IncrementalAudit.
    """

    def __init__(self):
        self._reference = IndexedMemory()
        self._ready = True

    def advance(self, base_tip, records, trusted_tip):
        ref = self._reference
        if (not self._ready or type(base_tip) is not bytes or base_tip != ref.tip
                or type(trusted_tip) is not bytes or len(trusted_tip) != 32):
            return False
        self._ready = False
        try:
            for raw in records:
                if type(raw) is not bytes:
                    return False
                slot, fact = json.loads(raw)
                if type(slot) is not int:
                    return False
                if fact is not None:
                    if (type(fact) is not list or len(fact) != 3
                            or type(fact[0]) is not bool
                            or type(fact[1]) is not int or type(fact[2]) is not int):
                        return False
                    fact = tuple(fact)
                ref.update(slot, fact)
                if ref.history[-1] != raw:
                    return False
        except (ValueError, TypeError, RecursionError):
            return False
        self._ready = ref.tip == trusted_tip
        return self._ready

    def _accept(self, answer, query):
        ref = self._reference
        if (type(answer) is not Evidence or type(answer.tip) is not bytes
                or type(answer.query) is not tuple or answer.query != query
                or type(answer.path) is not tuple
                or any(type(n) is not int for n in answer.path)
                or (answer.objection is not None and type(answer.objection) is not int)):
            return False
        # Path records, endpoint, objection record and tip.
        if not ref.check_evidence(answer, query):
            return False
        if answer.objection is None and ref.support.get((True, *query)):
            return False
        return bool(answer.path) or _reach(ref.out, *query) is None

    def verify(self, trusted_tip, claims):
        if (not self._ready or type(trusted_tip) is not bytes
                or self._reference.tip != trusted_tip):
            return False
        for query, answer in claims:
            if (type(query) is not tuple or len(query) != 2
                    or any(type(v) is not int for v in query)
                    or not self._accept(answer, query)):
                return False
        return True
