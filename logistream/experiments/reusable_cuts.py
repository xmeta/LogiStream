"""Bounded reuse of directed non-reachability in the revision experiment."""
from dataclasses import dataclass

from logistream.experiments.point_reachability import PointMemory


@dataclass
class Cut:
    members: frozenset
    forward: bool
    crossings: int = 0
    restored: bool = False
    source_sum: int = 0
    target_sum: int = 0

    def separates(self, x, y):
        if not self.forward:
            x, y = y, x
        return x in self.members and y not in self.members


class CutMemory(PointMemory):
    """Only distinct active edges change crossing counts. FIFO eviction."""
    def __init__(self, route):
        if route not in ("drop", "count", "portal"):
            raise ValueError(route)
        super().__init__("both")
        self.drop = route == "drop"
        self.portal = route == "portal"
        self.splits = 0
        self.cuts = []
        self.hits = self.restored_hits = 0

    def _change(self, x, y, insert):
        super()._change(x, y, insert)
        if self.drop:
            if insert and self.cuts:
                self.cuts = [c for c in self.cuts if not c.separates(x, y)]
            return
        for cut in self.cuts:
            if cut.separates(x, y):
                delta = 1 if insert else -1
                cut.crossings += delta
                if self.portal:
                    cut.source_sum += delta * x
                    cut.target_sum += delta * y
                if not cut.crossings:
                    cut.restored = True

    def _path(self, source, target):
        for cut in self.cuts:
            if not cut.crossings and cut.separates(source, target):
                self.hits += 1
                self.restored_hits += int(cut.restored)
                return ()
        if self.portal:
            for cut in self.cuts:
                if cut.crossings == 1 and cut.separates(source, target):
                    self.splits += 1
                    return self._via(source, target, cut.source_sum, cut.target_sum)
        return super()._path(source, target)

    def _via(self, source, target, x, y):
        # Any simple path crosses x -> y. Only the two subpaths may be empty.
        prefix = suffix = ()
        if source != x:
            prefix = super()._path(source, x)
            if not prefix:
                return ()
        if y != target:
            suffix = super()._path(y, target)
            if not suffix:
                return ()
        record = next(iter(self.support[False, x, y]))
        return prefix + (record,) + suffix

    def _miss(self, pred, succ, forward):
        # Exactly one exhausted frontier suffices. Forward is closed under
        # successors, reverse under predecessors. Neither excludes self-cycles.
        members = frozenset(pred if forward else succ)
        if len(self.cuts) == 8:
            self.cuts.pop(0)
        self.cuts.append(Cut(members, forward))
        return ()
