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
import os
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

    def commit(self):
        """End one version. Only routes with durable derived state need it."""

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
    """B2: breadth-first search in SQL over a table of live edges.

    Each level inserts the unseen heads of the frontier's edges into a
    temporary visited table with their first parent, and only those become the
    next frontier, so every vertex is expanded at most once. The path is read
    back through the parents.

    ``resume=True`` reopens an existing file without clearing it. The ledger is
    then replayed without writing edges, and ``resumed`` checks that the stored
    table equals the live edges of the replayed ledger. ``commit`` ends the
    transaction of one version.
    """

    def __init__(self, path=":memory:", *, proofs=True, resume=False):
        super().__init__(proofs=proofs)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS e(x INTEGER, y INTEGER,"
                        " PRIMARY KEY (x, y)) WITHOUT ROWID")
        self.db.execute("CREATE TEMP TABLE visited(v INTEGER PRIMARY KEY, p INTEGER, d INTEGER)")
        self.db.execute("CREATE INDEX temp.visited_d ON visited(d)")
        self.db.execute("CREATE TEMP TABLE frontier(v INTEGER PRIMARY KEY)")
        self.replaying = resume
        if not resume:
            self.db.execute("DELETE FROM e")
        self.db.execute("BEGIN")
        self.expanded = 0

    def _change(self, x, y, insert):
        super()._change(x, y, insert)
        if self.replaying:
            return
        if insert:
            self.db.execute("INSERT INTO e VALUES (?, ?)", (x, y))
        else:
            self.db.execute("DELETE FROM e WHERE x = ? AND y = ?", (x, y))

    def resumed(self):
        """Stop replaying. Refuse a stored table that differs from the ledger."""
        stored = set(self.db.execute("SELECT x, y FROM e"))
        live = {(x, y) for x, ys in self.out.items() for y in ys}
        if stored != live:
            raise ValueError("stored edges differ from the ledger")
        self.replaying = False

    def commit(self):
        self.db.execute("COMMIT")
        self.db.execute("BEGIN")

    def _search(self, root, target):
        db = self.db
        db.execute("DELETE FROM visited")
        db.execute("DELETE FROM frontier")
        db.execute("INSERT INTO frontier VALUES (?)", (root,))
        depth = 0
        while True:
            depth += 1
            self.expanded += db.execute("SELECT count(*) FROM frontier").fetchone()[0]
            # Edge order decides the first parent; any parent at depth - 1 is valid.
            db.execute("INSERT OR IGNORE INTO visited SELECT e.y, e.x, ? FROM frontier"
                       " JOIN e ON e.x = frontier.v ORDER BY e.x, e.y", (depth,))
            if db.execute("SELECT 1 FROM visited WHERE v = ?", (target,)).fetchone():
                return True
            db.execute("DELETE FROM frontier")
            # The root is never expanded twice: a return to it only proves a cycle.
            if not db.execute("INSERT INTO frontier SELECT v FROM visited"
                              " WHERE d = ? AND v != ?", (depth, root)).rowcount:
                return False

    def _reachable(self, root, target):
        return self._search(root, target)

    def _hops(self, root, target):
        if not self._search(root, target):
            return None
        hops, y = [target], target
        while True:
            (x,) = self.db.execute("SELECT p FROM visited WHERE v = ?", (y,)).fetchone()
            if x == root:
                return hops[::-1]
            hops.append(x)
            y = x

    def close(self):
        self.db.execute("COMMIT")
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


class RawLog:
    """Durable copy of the trusted raw records, shared by every route in H-A3.

    One record per line. ``flush`` ends a version: it writes a commit line,
    then fsyncs. Only versions followed by a commit line are complete, so a
    crash in the middle of a version loses that whole version and nothing
    else. Opening a log cuts it back to the last commit line and fsyncs before
    anything is appended, so a torn tail never joins the next record.
    """

    COMMIT = b"."

    def __init__(self, path):
        self.path = path
        self.file = open(path, "a+b")
        self.file.seek(0)
        end = self._complete(self.file.read())
        self.file.truncate(end)
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.seek(end)

    @classmethod
    def _complete(cls, data):
        """Length of the prefix that ends with the last commit line."""
        end = pos = 0
        for line in data.split(b"\n")[:-1]:  # the part after the last newline is torn
            pos += len(line) + 1
            if line == cls.COMMIT:
                end = pos
        return end

    def append(self, records):
        for raw in records:
            if b"\n" in raw or raw == self.COMMIT:
                raise ValueError("record cannot be stored as one line")
            self.file.write(raw + b"\n")

    def flush(self):
        self.file.write(self.COMMIT + b"\n")
        self.file.flush()
        os.fsync(self.file.fileno())

    def close(self):
        self.file.close()

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            data = f.read()
        return [line for line in data[:cls._complete(data)].splitlines()
                if line != cls.COMMIT]


def restore(route, records):
    """Replay raw records into a fresh route. Returns the route and its tip."""
    for raw in records:
        slot, fact = json.loads(raw)
        route.update(slot, None if fact is None else tuple(fact))
        if route.history[-1] != raw:
            raise ValueError("record does not round-trip")
    if isinstance(route, SQLiteRoute) and route.replaying:
        route.resumed()
    return route
