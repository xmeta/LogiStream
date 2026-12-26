"""Experimental online retention control for a single pinned audit stream."""
from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.revision_forest import Evidence
from logistream.experiments.versioned_rows import VersionedMemory


class ControlledRows(VersionedMemory):
    """Predict the reuse interval from completed generations only."""

    MAX_LAG = 3

    def __init__(self):
        super().__init__("fifo")
        self.trees = {}
        self._recent = []  # root identifiers survive a flush, proofs do not
        self._past = []  # newest first, each entry holds rows and changed sources
        self._size = 0
        self._work = 0
        self.horizon = 0

    def _choose(self):
        # A row accounts for its root and all certified endpoints. This is
        # a work proxy, not a timing prediction or a correctness condition.
        for lag, roots in enumerate(self._recent, 1):
            overlap = roots.intersection(self.trees)
            if overlap:
                weight = sum(1 + len(self.trees[x]) for x in overlap)
                if 4 * weight >= self._work:
                    return lag
        return 0

    def _rotate(self):
        self.horizon = self._choose()
        self._recent.insert(0, frozenset(self.trees))
        del self._recent[self.MAX_LAG:]
        self._past.insert(0, (self.trees, set()))
        del self._past[self.horizon:]
        self._size = sum(len(rows) for rows, _ in self._past)
        self.trees = {}
        self._work = 0

    def update(self, slot, assertion):
        if self.trees:
            self._rotate()
        if self._past:
            old = self.active.get(slot)
            for rows, dirty in self._past:
                if old and not old[0][0]:
                    dirty.add(old[0][1])
                if assertion is not None and not assertion[0]:
                    dirty.add(assertion[1])
                if len(dirty) > self.LIMIT:
                    self._size -= len(rows)
                    rows.clear()
                    dirty.clear()
        super().update(slot, assertion)

    def _recover(self, root):
        for rows, dirty in self._past:
            paths = rows.pop(root, None)
            if paths is not None:
                self._size -= 1
                if root not in dirty and paths.keys().isdisjoint(dirty):
                    self.reused += 1
                    return paths
                break
        return None

    def _evict(self):
        for rows, _ in reversed(self._past):
            if rows:
                rows.popitem()
                return
        paths = self.trees.pop(next(iter(self.trees)))
        self._work -= 1 + len(paths)

    def ask(self, root, target):
        paths = self.trees.get(root)
        if paths is None:
            if self._past:
                paths = self._recover(root)
            if paths is None:
                paths = self._build(root)
                self.builds += 1
            if self._size == self.LIMIT:
                self._evict()
            else:
                self._size += 1
            self.trees[root] = paths
            self._work += 1 + len(paths)
        query = root, target
        return Evidence(self.tip, query, paths.get(target, ()), self._objections.get(query))


class ControlledAudit(IncrementalAudit):
    """Same advance/verify contract; only cache retention is predicted."""

    def __init__(self):
        self._reference = ControlledRows()
        self._ready = True

    @property
    def horizon(self):
        return self._reference.horizon
