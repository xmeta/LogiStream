"""Topology-only predecessor candidates, backed by a global free list."""
from array import array
from sys import getsizeof

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.target_sleep import ShortRows


class LiveIndex:
    """Each edge contributes one source to its target bucket, without provenance."""
    BUCKETS = 1024
    __slots__ = ("out", "sources", "links", "free", "cursor", "steps", "recycled")

    def __init__(self, out, capacity):
        if not 0 <= capacity <= 65535:
            raise ValueError("invalid link capacity")
        self.out = out
        self.sources = array("i", [0]) * (capacity + 1)
        # First BUCKETS cells are chain heads. Node zero terminates a chain.
        self.links = array("H", [0]) * (self.BUCKETS + capacity + 1)
        self.free = self.steps = self.recycled = 0
        self.cursor = 1

    def size(self):
        return getsizeof(self) + getsizeof(self.sources) + getsizeof(self.links)

    def add(self, x, y):
        if not -(1 << 31) <= x < (1 << 31) or self.sources.itemsize < 4:
            return False
        if self.free:
            i = self.free
            self.free = self.links[self.BUCKETS + i]
            self.recycled += 1
        elif self.cursor < len(self.sources):
            i = self.cursor
            self.cursor += 1
        else:
            return False
        bucket = y % self.BUCKETS
        self.sources[i] = x
        self.links[self.BUCKETS + i] = self.links[bucket]
        self.links[bucket] = i
        return True

    def remove(self, x, y):
        # Same source, same bucket: indistinguishable copies are interchangeable.
        link = y % self.BUCKETS
        while self.links[link]:
            i = self.links[link]
            self.steps += 1
            if self.sources[i] == x:
                self.links[link] = self.links[self.BUCKETS + i]
                self.links[self.BUCKETS + i] = self.free
                self.free = i
                return
            link = self.BUCKETS + i
        raise ValueError("missing reverse edge")

    def get(self, target, default=()):
        # The cut traversal already deduplicates sources. Check the exact
        # forward edge even if multiple endpoints share the bucket.
        i = self.links[target % self.BUCKETS]
        while i:
            x = self.sources[i]
            if target in self.out.get(x, ()):
                yield x
            i = self.links[self.BUCKETS + i]


class LiveRows(ShortRows):
    EXTRA = 512

    def __init__(self, budget):
        super().__init__(budget, "miss")
        self.reverse = None
        self.reuses = self.releases = self.index_peak = 0

    def _change(self, x, y, insert):
        super()._change(x, y, insert)
        if self.reverse is None:
            return
        if not insert:
            self.reverse.remove(x, y)
        elif not self.reverse.add(x, y):
            # Never use a partial candidate set to certify non-reachability.
            self.base_bytes -= self.reverse.size()
            self.reverse = None
            self.releases += 1
            self._publish(self.cuts)

    def _reverse(self):
        if self.reverse is not None:
            self.reuses += 1
            return self.reverse
        capacity = self.edge_count + self.EXTRA
        if capacity > 65535 or 6 * capacity > self.budget:
            return super()._reverse()
        table = LiveIndex(self.out, capacity)
        if table.size() > self.budget:
            return super()._reverse()
        for x, targets in self.out.items():
            for y in targets:
                if not table.add(x, y):
                    return super()._reverse()
        self.reverse = table
        self.scans += 1
        self.index_peak = max(self.index_peak, table.size())
        self.base_bytes += table.size()
        self._publish(self.cuts)
        return table


class LiveAudit(IncrementalAudit):
    def __init__(self, budget):
        self._reference = LiveRows(budget)
        self._ready = True
