"""Suspend reverse-cut accounting after an unproductive observation window."""
from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.target_cuts import TargetRows
from logistream.experiments.two_hop_gate import TwoHopRows


class ShortRows(TargetRows):
    WINDOW = 64
    THRESHOLD = 8


class SleepRows(ShortRows):
    SKIP_BUILDS = 128

    def __init__(self, budget):
        super().__init__(budget, "miss")
        self.resume_at = self.sleeps = self.wakes = self.last_hits = 0

    def _refresh(self):
        scans = self.scans
        super()._refresh()
        if scans == self.scans and self.hits == self.last_hits:
            # Release even the reservation for previously invalidated cuts.
            self._publish({})
            self.sleeps += 1
            self.resume_at = self.builds + self.SKIP_BUILDS
        self.last_hits = self.hits

    def _probe(self, root, target):
        if self.resume_at:
            if self.builds < self.resume_at:
                return TwoHopRows._probe(self, root, target)
            self.resume_at = 0
            self.wakes += 1
        return super()._probe(root, target)


class SleepAudit(IncrementalAudit):
    def __init__(self, budget, *, sleep=True):
        self._reference = SleepRows(budget) if sleep else ShortRows(budget, "miss")
        self._ready = True


class WatchRows(SleepRows):
    """Watch a single negative miss for recurrence among the next seven."""
    HORIZON = 7

    def __init__(self, budget, *, recent=False):
        super().__init__(budget)
        self.recent = recent
        self.watched = None
        self.remaining = self.early = self.sampled = 0

    def _probe(self, root, target):
        if not self.resume_at or self.builds >= self.resume_at:
            self.remaining = 0
            self.watched = None
            return super()._probe(root, target)
        before = self.builds
        path = TwoHopRows._probe(self, root, target)
        if path and self.recent and self.remaining and self.builds != before:
            # Under sparse failures, a match can otherwise span many successes.
            self.remaining -= 1
        if not path and self.builds != before:
            self.sampled += 1
            if not self.remaining:
                self.watched = target
                self.remaining = self.HORIZON
            elif self.watched == target and self.builds < self.resume_at:
                # The triggering query is already answered. Start counting
                # on the next probe without replaying or double-charging it.
                self.resume_at = self.builds
                self.early += 1
            else:
                self.remaining -= 1
        return path


class WatchAudit(IncrementalAudit):
    def __init__(self, budget, *, recent=False):
        self._reference = WatchRows(budget, recent=recent)
        self._ready = True
