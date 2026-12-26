"""Keep a row across revisions only while queries continue to demand it."""
from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.revision_forest import Evidence
from logistream.experiments.versioned_rows import VersionedMemory


class DemandRows(VersionedMemory):
    """Two generations sharing one row budget. Only positive changes matter."""

    def __init__(self):
        super().__init__("fifo")
        self.trees = {}
        self._previous = {}
        self._dirty = set()

    def update(self, slot, assertion):
        # Rotate once on the first update after a query. If several updates
        # arrive before the next query, keep accumulating changed sources.
        if self.trees:
            self._previous, self.trees = self.trees, {}
            self._dirty.clear()
        if self._previous:
            old = self.active.get(slot)
            for fact in (old[0] if old else None, assertion):
                if fact is not None and not fact[0]:
                    self._dirty.add(fact[1])
            if len(self._dirty) > self.LIMIT:
                self._previous.clear()
                self._dirty.clear()
        super().update(slot, assertion)

    def ask(self, root, target):
        paths = self.trees.get(root)
        if paths is None:
            paths = self._previous.pop(root, None)
            if (paths is not None and root not in self._dirty
                    and paths.keys().isdisjoint(self._dirty)):
                self.reused += 1
            else:
                paths = self._build(root)
                self.builds += 1
            if len(self.trees) + len(self._previous) == self.LIMIT:
                if self._previous:
                    self._previous.popitem()
                else:
                    del self.trees[next(iter(self.trees))]
            self.trees[root] = paths
        query = root, target
        return Evidence(self.tip, query, paths.get(target, ()), self._objections.get(query))


class AdaptiveAudit(IncrementalAudit):
    """Use the unchanged pinned-tip protocol with a demand-based cache."""

    def __init__(self):
        self._reference = DemandRows()
        self._ready = True


class GraceRows(DemandRows):
    """Give an unused row one extra generation within the same total budget."""

    def __init__(self):
        super().__init__()
        self._older = {}
        self._older_dirty = set()

    def update(self, slot, assertion):
        if self.trees:
            self._older = self._previous
            self._older_dirty = self._dirty.copy()
        if self._older:
            old = self.active.get(slot)
            for fact in (old[0] if old else None, assertion):
                if fact is not None and not fact[0]:
                    self._older_dirty.add(fact[1])
            if len(self._older_dirty) > self.LIMIT:
                self._older.clear()
                self._older_dirty.clear()
        super().update(slot, assertion)

    def ask(self, root, target):
        paths = self._older.pop(root, None)
        if (paths is not None and root not in self._older_dirty
                and paths.keys().isdisjoint(self._older_dirty)):
            # Both intervals passed. Let the parent account for the hit.
            self._previous[root] = paths
        if (self._older and root not in self.trees and root not in self._previous
                and len(self._older) + len(self.trees) + len(self._previous) == self.LIMIT):
            self._older.popitem()
        return super().ask(root, target)


class GraceAudit(IncrementalAudit):
    def __init__(self):
        self._reference = GraceRows()
        self._ready = True
