"""Byte-budgeted checked rows for one trusted append-only audit stream."""
from bisect import bisect_left, insort
from dataclasses import dataclass
from sys import getsizeof
from time import perf_counter_ns

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.revision_forest import Evidence, explore
from logistream.experiments.versioned_rows import VersionedMemory


@dataclass(slots=True)
class _Entry:
    version: int
    paths: dict
    size: int
    density: float = 0.0
    priority: float = 0.0


def payload_bytes(paths, compact):
    """Owned containers only. Keys and record integers are borrowed from the ledger."""
    return getsizeof(paths) + (0 if compact else sum(map(getsizeof, paths.values())))


class BudgetRows(VersionedMemory):
    """Cap retained proof payload, excluding live indexes and policy metadata."""

    def __init__(self, budget, *, compact=True, policy="lru"):
        if type(budget) is not int or budget < 0:
            raise ValueError("invalid byte budget")
        if policy not in ("lru", "gds", "repeat"):
            raise ValueError("unknown admission or eviction policy")
        super().__init__("fifo")
        self.budget = budget
        self.compact = compact
        self.strategy = policy
        self.used = self.peak = self.evictions = self.oversize = 0
        self._prices = []
        self._floor = 0.0
        if policy == "repeat":
            # Use the existing 256-query admission history.
            self.policy = "select"

    def _last_edges(self, root):
        # Same traversal order, prefix and closure checks as SharedMemory._build.
        # Keep the last support, borrowing the predecessor from the live index.
        paths = {}
        for y, x in explore(self.out, root).items():
            n = self._edges.get(x, {}).get(y)
            if n is None or (x != root and x not in paths):
                raise ValueError("unjustified edge")
            paths[y] = n
        for x in (root, *paths):
            for y in self._edges.get(x, ()):
                if y not in paths:
                    raise ValueError("incomplete row")
        return paths

    def _path(self, paths, root, target):
        if not self.compact:
            return paths.get(target, ())
        if target not in paths:
            return ()
        reverse = []
        # A positive-length return to the root must include the closing edge.
        for _ in range(len(paths)):
            n = paths[target]
            reverse.append(n)
            target = self.live[n][2][1]
            if target == root:
                reverse.reverse()
                return tuple(reverse)
        raise ValueError("cyclic predecessor chain")

    def _unprice(self, root, entry):
        key = (entry.priority, root)
        self._prices.pop(bisect_left(self._prices, key))

    def _price(self, root, entry):
        entry.priority = self._floor + entry.density
        insort(self._prices, (entry.priority, root))

    def _store(self, root, entry):
        while self.used + entry.size > self.budget or len(self.trees) >= self.LIMIT:
            if self.strategy == "gds":
                self._floor, victim = self._prices.pop(0)
                removed = self.trees.pop(victim)
            else:
                _, removed = self.trees.popitem(last=False)
            self.used -= removed.size
            self.evictions += 1
        self.trees[root] = entry
        if self.strategy == "gds":
            self._price(root, entry)
        self.used += entry.size
        self.peak = max(self.peak, self.used)

    def _checked_path(self, root, target):
        admit = self.strategy != "repeat" or self._admit(root)
        entry = self.trees.get(root)
        version = len(self.history)
        if entry is not None:
            if self.strategy == "gds":
                self._unprice(root, entry)
            if entry.version != version:
                # Include the root even for an empty row, and invalidate on
                # replacement of a support even when the graph is unchanged.
                if self._changed.get(root, 0) > entry.version or any(
                        self._changed.get(x, 0) > entry.version for x in entry.paths):
                    self.used -= entry.size
                    del self.trees[root]
                    entry = None
                else:
                    entry.version = version
                    self.reused += 1
        if entry is None:
            start = perf_counter_ns() if self.strategy == "gds" else 0
            paths = self._last_edges(root) if self.compact else self._build(root)
            cost = perf_counter_ns() - start if self.strategy == "gds" else 0
            self.builds += 1
            if admit:
                size = payload_bytes(paths, self.compact)
                if size <= self.budget:
                    self._store(root, _Entry(version, paths, size, cost / size))
                else:
                    self.oversize += 1
        else:
            paths = entry.paths
            if self.strategy == "gds":
                self._price(root, entry)
            else:
                self.trees.move_to_end(root)
        return self._path(paths, root, target)

    def ask(self, root, target):
        q = root, target
        return Evidence(self.tip, q, self._checked_path(root, target), self._objections.get(q))


class BudgetAudit(IncrementalAudit):
    """Select proof format and replacement policy without changing verification."""

    def __init__(self, budget, *, compact=True, policy="lru"):
        self._reference = BudgetRows(budget, compact=compact, policy=policy)
        self._ready = True


class PrefixRows(BudgetRows):
    """Expand requested paths in place when spare payload capacity permits."""

    def __init__(self, budget):
        super().__init__(budget, compact=True, policy="lru")

    def _path(self, paths, root, target):
        if target not in paths:
            return ()
        node = target
        reverse = []
        for _ in range(len(paths)):
            item = paths[node]
            if type(item) is tuple:
                if not reverse:
                    return item
                prefix = item
                break
            reverse.append(item)
            node = self.live[item][2][1]
            if node == root:
                prefix = ()
                break
        else:
            raise ValueError("cyclic predecessor chain")
        reverse.reverse()
        path = prefix + tuple(reverse)
        entry = self.trees.get(root)
        if entry is not None:
            extra = getsizeof(path)
            if self.used + extra <= self.budget:
                # Replacing an integer reference does not grow the dict.
                paths[target] = path
                entry.size += extra
                self.used += extra
                self.peak = max(self.peak, self.used)
        return path


class PrefixAudit(IncrementalAudit):
    def __init__(self, budget):
        self._reference = PrefixRows(budget)
        self._ready = True
