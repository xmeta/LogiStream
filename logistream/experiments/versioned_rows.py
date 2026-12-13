"""Single-writer, lazy invalidation of checked reachability rows."""
from collections import Counter, OrderedDict, deque

from logistream.experiments.checked_rows import SharedMemory
from logistream.experiments.indexed_memory import IndexedMemory
from logistream.experiments.revision_forest import Evidence


class VersionedMemory(SharedMemory):
    LIMIT = 256

    def __init__(self, policy):
        if policy not in ("flush", "fifo", "select"):
            raise ValueError(policy)
        super().__init__()
        self.policy = policy
        # The ledger must not clear rows itself for the two retaining policies.
        self.route = "flush" if policy == "flush" else "fresh"
        self.trees = OrderedDict()
        self._edges = {}
        self._records = {}
        self._changed = {}
        self._recent = deque()
        self._counts = Counter()
        self.builds = self.reused = 0

    def _index(self, fact, n, insert):
        negative, x, y = fact
        if insert:
            if self._fact(n) != fact:
                raise ValueError("invalid live record")
            records = self._records.setdefault(fact, {})
            records[n] = None
        else:
            records = self._records[fact]
            del records[n]
            if not records:
                del self._records[fact]
        if negative:
            table, key = self._objections, (x, y)
        else:
            self._changed[x] = len(self.history)
            table, key = self._edges.setdefault(x, {}), y
        if records:
            table[key] = next(iter(records))
        else:
            del table[key]
            if not negative and not table:
                del self._edges[x]

    def update(self, slot, assertion):
        old = self.active.get(slot)
        IndexedMemory.update(self, slot, assertion)
        if old is not None:
            self._index(*old, False)
        if assertion is not None:
            self._index(assertion, len(self.history), True)

    def _admit(self, root):
        if self.policy != "select":
            return True
        repeat = self._counts[root] > 0
        if len(self._recent) == self.LIMIT:
            oldest = self._recent.popleft()
            self._counts[oldest] -= 1
            if not self._counts[oldest]:
                del self._counts[oldest]
        self._recent.append(root)
        self._counts[root] += 1
        return repeat

    def ask(self, root, target):
        admit = self._admit(root)
        version = len(self.history)
        row = self.trees.get(root)
        if row is not None:
            checked, paths = row
            if checked != version:
                # Include the root even when the old answer set was empty.
                if self._changed.get(root, 0) > checked or any(
                        self._changed.get(v, 0) > checked for v in paths):
                    del self.trees[root]
                    row = None
                else:
                    self.trees[root] = version, paths
                    self.reused += 1
        if row is None:
            paths = self._build(root)
            self.builds += 1
            if admit:
                if len(self.trees) == self.LIMIT:
                    self.trees.popitem(last=False)
                self.trees[root] = version, paths
        query = root, target
        return Evidence(self.tip, query, paths.get(target, ()), self._objections.get(query))


class SparseSupports(VersionedMemory):
    """Allocate a support collection only while multiple records back a fact."""

    def __init__(self):
        super().__init__("flush")

    def _index(self, fact, n, insert):
        negative, x, y = fact
        if negative:
            table, key = self._objections, (x, y)
        else:
            table, key = self._edges.setdefault(x, {}), y
        if insert:
            if self._fact(n) != fact:
                raise ValueError("invalid live record")
            if key not in table:
                table[key] = n
            else:
                if fact not in self._records:
                    self._records[fact] = {table[key]: None}
                self._records[fact][n] = None
        elif fact in self._records:
            records = self._records[fact]
            del records[n]
            table[key] = next(iter(records))
            if len(records) == 1:
                del self._records[fact]
        else:
            if table[key] != n:
                raise ValueError("wrong support")
            del table[key]
            if not negative and not table:
                del self._edges[x]
