"""Count possible last edges of non-direct paths in a bounded, lossy table."""
from array import array
from sys import getsizeof

from logistream.experiments.folding_masks import FoldingRows
from logistream.experiments.incremental_audit import IncrementalAudit


class TwoHopRows(FoldingRows):
    SLOTS = 4096
    SATURATED = 65535

    def __init__(self, budget):
        super().__init__(budget, "rows")
        table = array("H", [0]) * self.SLOTS
        self.ends = None
        if getsizeof(table) <= budget:
            self.ends = table
            self.mask_bytes = self.payload_peak = getsizeof(table)
            self.budget -= self.mask_bytes
        self.adjustments = 0

    def _adjust(self, target, delta):
        slot = target % self.SLOTS
        count = self.ends[slot]
        # An overflowing bucket is permanently inconclusive. In particular,
        # withdrawals must never take a saturated bucket back to zero.
        if count < self.SATURATED:
            self.ends[slot] = count + delta
        self.adjustments += 1

    def _change(self, x, y, insert):
        had_input = x in self.incoming
        was_middle = y in self.incoming
        super()._change(x, y, insert)
        if self.ends is None:
            return
        delta = 1 if insert else -1
        if had_input:
            self._adjust(y, delta)
        if was_middle != (y in self.incoming):
            # Use post-edit neighbors. For x == y this adds a first loop
            # exactly once and does not subtract a last loop twice.
            for target in self.out.get(y, ()):
                self._adjust(target, delta)

    def _probe(self, root, target):
        # MaskRows.ask already checked direct edges and empty endpoints.
        if self.ends is not None and not self.ends[target % self.SLOTS]:
            self.excluded += 1
            return ()
        return self._checked_path(root, target)


class TwoHopAudit(IncrementalAudit):
    def __init__(self, budget):
        self._reference = TwoHopRows(budget)
        self._ready = True
