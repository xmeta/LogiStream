"""On-demand reverse cuts supplement the live two-hop gate."""
from sys import getsizeof

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.two_hop_gate import TwoHopRows


class TargetRows(TwoHopRows):
    WINDOW = 256
    THRESHOLD = 32
    LIMIT_CUTS = 4

    def __init__(self, budget, policy):
        if policy not in ("frequency", "miss"):
            raise ValueError("unknown policy")
        super().__init__(budget)
        self.by_miss = policy == "miss"
        self.base_bytes = self.mask_bytes
        self.cuts = {}
        self.counts = {}
        self.probes = self.scans = self.hits = self.invalidated = 0
        self.peak_cut_bytes = 0

    def _publish(self, cuts):
        size = (getsizeof(cuts) + sum(map(getsizeof, cuts.values()))) if cuts else 0
        if self.base_bytes + size > self.capacity:
            raise ValueError("cut budget exceeded")
        self.mask_bytes = self.base_bytes + size
        self.budget = self.capacity - self.mask_bytes
        while self.used > self.budget:
            _, entry = self.trees.popitem(last=False)
            self.used -= entry.size
            self.evictions += 1
        self.cuts = cuts
        self.peak_cut_bytes = max(self.peak_cut_bytes, size)
        self.payload_peak = max(self.payload_peak, self.mask_bytes + self.used)

    def _change(self, x, y, insert):
        super()._change(x, y, insert)
        if insert and self.cuts:
            # A cut contains its target and is closed under predecessors.
            # Deletions preserve closure, insertions from outside may break it.
            for target, cut in tuple(self.cuts.items()):
                if y in cut and x not in cut:
                    del self.cuts[target]
                    self.invalidated += 1
            # Keep the previous reservation until the next publication.

    def _reverse(self):
        self.scans += 1
        reverse = {}
        for x, targets in self._edges.items():
            for y in targets:
                reverse.setdefault(y, []).append(x)
        return reverse

    def _refresh(self):
        wanted = [t for t in self.counts if self.counts[t] >= self.THRESHOLD
                  and t not in self.cuts]
        self.counts.clear()
        self.probes = 0
        if not wanted or self.capacity - self.base_bytes < getsizeof({0: 0}) + getsizeof(set()):
            return
        reverse = self._reverse()
        retained = self.cuts.copy()
        for target in wanted[:self.LIMIT_CUTS]:
            cut = {target}
            stack = [target]
            while stack:
                for x in reverse.get(stack.pop(), ()):
                    if x not in cut:
                        cut.add(x)
                        stack.append(x)
            trial = dict(retained)
            trial[target] = cut
            while len(trial) > self.LIMIT_CUTS or (
                    self.base_bytes + getsizeof(trial) + sum(map(getsizeof, trial.values()))
                    > self.capacity):
                if len(trial) == 1:
                    break
                del trial[next(iter(trial))]
            else:
                retained = trial
        self._publish(retained)

    def _probe(self, root, target):
        if self.ends is not None and not self.ends[target % self.SLOTS]:
            self.excluded += 1
            return ()
        cut = self.cuts.get(target)
        if cut is not None and root not in cut:
            self.hits += 1
            return ()
        before = self.builds
        path = self._checked_path(root, target)
        if cut is None and (not self.by_miss or (not path and self.builds != before)):
            self.counts[target] = self.counts.get(target, 0) + 1
        self.probes += 1
        if self.probes == self.WINDOW:
            self._refresh()
        return path


class TargetAudit(IncrementalAudit):
    def __init__(self, budget, policy):
        self._reference = TargetRows(budget, policy)
        self._ready = True
