"""Development only: bounded retained row payload plus foldable endpoint masks."""
from sys import getsizeof

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.reachability_masks import MaskRows, closure_masks

SMALL, LARGE = 256, 2048
WIDTH = 32  # one 256-bit endpoint mask
POLICIES = ("rows", "small", "large", "drop", "fold")


class Packed:
    """Source collisions add candidates. They never remove endpoint bits."""
    __slots__ = ("data", "slots")

    def __init__(self, slots):
        self.slots = slots
        self.data = bytearray(slots * WIDTH)

    def size(self):
        return getsizeof(self) + getsizeof(self.data)

    def get(self, node, default=0):
        offset = (node % self.slots) * WIDTH
        return int.from_bytes(self.data[offset:offset + WIDTH], "little")

    def fill(self, masks):
        for node, bits in masks.items():
            offset = (node % self.slots) * WIDTH
            self.data[offset:offset + WIDTH] = (self.get(node) | bits).to_bytes(WIDTH, "little")

    def fold(self):
        # Each block has the same layout modulo SMALL. OR whole blocks.
        if self.slots != LARGE:
            raise ValueError("only the large table can fold")
        result = Packed(SMALL)
        width = len(result.data)
        bits = 0
        for offset in range(0, len(self.data), width):
            bits |= int.from_bytes(self.data[offset:offset + width], "little")
        result.data[:] = bits.to_bytes(width, "little")
        return result


class FoldingRows(MaskRows):
    """Switch only after a completed window of probes, using no future labels."""
    LIMIT = 4096
    WINDOW = 128

    def __init__(self, budget, policy):
        if policy not in POLICIES:
            raise ValueError("unknown allocation policy")
        super().__init__(budget, "paired")
        self.enabled = False
        self.capacity = budget
        self.allocation = policy
        self.mask_bytes = self.payload_peak = 0
        self.folds = self.drops = self.resumes = 0
        self.probes = self.negative = self.previous_builds = 0
        self.pending = {"small": SMALL, "large": LARGE}.get(policy, 0)

    def _store(self, root, entry):
        super()._store(root, entry)
        self.payload_peak = max(self.payload_peak, self.used + self.mask_bytes)

    def _replace(self, table):
        charge = table.size() if table is not None else 0
        if charge > self.capacity:
            raise ValueError("mask exceeds capacity")
        self.budget = self.capacity - charge
        while self.used > self.budget:
            _, entry = self.trees.popitem(last=False)
            self.used -= entry.size
            self.evictions += 1
        self.masks = table
        self.mask_bytes = charge
        self.payload_peak = max(self.payload_peak, self.used + charge)

    def _enable(self, slots):
        if self.masks is not None:
            self.resumes += 1
        else:
            table = Packed(slots)
            if table.size() > self.capacity:
                return
            table.fill(closure_masks(self._edges))
            self._replace(table)
            self.starts = self.spill = 0
            self.compilations += 1
        self.enabled = True

    def _rotate(self):
        fresh = self.builds - self.previous_builds
        if not self.enabled and self.negative >= 96 and fresh >= 64:
            self.pending = LARGE
        elif self.enabled and self.negative <= 32:
            if self.allocation == "drop":
                self._replace(None)
                self.drops += 1
            elif self.masks.slots == LARGE:
                self._replace(self.masks.fold())
                self.folds += 1
            self.enabled = False
        self.probes = self.negative = 0
        self.previous_builds = self.builds

    def _probe(self, root, target):
        if self.pending:
            self._enable(self.pending)
            self.pending = 0
        # Only bypass reads. Paired insertion tracking stays on during sleep.
        path = super()._probe(root, target) if self.enabled else self._checked_path(root, target)
        if self.allocation in ("drop", "fold"):
            self.probes += 1
            self.negative += not path
            if self.probes == self.WINDOW:
                self._rotate()
        return path


class FoldingAudit(IncrementalAudit):
    def __init__(self, budget, policy):
        self._reference = FoldingRows(budget, policy)
        self._ready = True
