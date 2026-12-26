"""Lazy, bounded reverse adjacency for short-window target cuts."""
from array import array
from sys import getsizeof

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.target_sleep import ShortRows


class Reverse:
    """Zero-terminated bucket chains of (live record ID, next offset)."""
    BUCKETS = 1024
    EXTRA = 512
    __slots__ = ("table", "cursor", "live")

    def __init__(self, live):
        self.live = live
        self.cursor = self.BUCKETS
        self.table = array("I", [0]) * (self.BUCKETS + 2 * (len(live) + self.EXTRA))

    def size(self):
        return getsizeof(self) + getsizeof(self.table)

    def add(self, record, target):
        i = self.cursor
        if i >= len(self.table) or max(i, record) >= 1 << (8 * self.table.itemsize):
            return False
        bucket = target % self.BUCKETS
        self.table[i] = record
        self.table[i+1] = self.table[bucket]
        self.table[bucket] = i
        self.cursor += 2
        return True

    def get(self, target, default=()):
        i = self.table[target % self.BUCKETS]
        while i:
            entry = self.live.get(self.table[i])
            if entry is not None:
                _, source, end = entry[2]
                if end == target:
                    yield source
            i = self.table[i+1]


class RecycleReverse(Reverse):
    """When full, reuse a dead node in the same bucket without relinking."""
    __slots__ = ()

    def add(self, record, target):
        if super().add(record, target):
            return True
        if record >= 1 << (8 * self.table.itemsize):
            return False
        i = self.table[target % self.BUCKETS]
        for _ in range(8):
            if not i:
                break
            if self.table[i] not in self.live:
                self.table[i] = record
                return True
            i = self.table[i+1]
        return False


class ReverseRows(ShortRows):
    def __init__(self, budget, delay=False, recycle=False):
        super().__init__(budget, "miss")
        self.delay = delay
        self.factory = RecycleReverse if recycle else Reverse
        self.reverse = None
        self.reuses = self.releases = self.index_peak = 0

    def _index(self, fact, n, insert):
        super()._index(fact, n, insert)
        # Only insertions need space. Deleted IDs vanish from live, and all
        # backing records are indexed so a duplicate may survive withdrawal.
        if self.reverse is not None and insert and not fact[0]:
            if not self.reverse.add(n, fact[2]):
                self.base_bytes -= self.reverse.size()
                self.reverse = None
                self.releases += 1
                self._publish(self.cuts)

    def _reverse(self):
        if self.reverse is not None:
            self.reuses += 1
            return self.reverse
        if (self.delay and not self.scans) or 2 * len(self.live) * array("I").itemsize > self.budget:
            return super()._reverse()
        candidate = self.factory(self.live)
        if candidate.size() > self.budget:
            return super()._reverse()
        for n, (_, _, (negative, _, target)) in self.live.items():
            if not negative and not candidate.add(n, target):
                return super()._reverse()
        self.scans += 1
        self.reverse = candidate
        self.index_peak = max(self.index_peak, candidate.size())
        self.base_bytes += candidate.size()
        self._publish(self.cuts)
        return candidate


class ReverseAudit(IncrementalAudit):
    def __init__(self, budget, delay=False, recycle=False):
        self._reference = ReverseRows(budget, delay, recycle)
        self._ready = True
