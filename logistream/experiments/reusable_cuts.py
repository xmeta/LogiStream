"""Bounded reuse of directed non-reachability in the revision experiment."""
from dataclasses import dataclass

from logistream.experiments.point_reachability import PointMemory


@dataclass
class Cut:
    members: frozenset
    forward: bool
    crossings: int = 0
    restored: bool = False

    def separates(self, x, y):
        if not self.forward:
            x, y = y, x
        return x in self.members and y not in self.members


class CutMemory(PointMemory):
    """Only distinct active edges change crossing counts. FIFO eviction."""
    def __init__(self, route):
        if route not in ("drop", "count"):
            raise ValueError(route)
        super().__init__("both")
        self.drop = route == "drop"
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
                cut.crossings += 1 if insert else -1
                if not cut.crossings:
                    cut.restored = True

    def _path(self, source, target):
        for cut in self.cuts:
            if not cut.crossings and cut.separates(source, target):
                self.hits += 1
                self.restored_hits += int(cut.restored)
                return ()
        return super()._path(source, target)

    def _miss(self, pred, succ, forward):
        # Exactly one exhausted frontier suffices. Forward is closed under
        # successors, reverse under predecessors. Neither excludes self-cycles.
        members = frozenset(pred if forward else succ)
        if len(self.cuts) == 8:
            self.cuts.pop(0)
        self.cuts.append(Cut(members, forward))
        return ()
