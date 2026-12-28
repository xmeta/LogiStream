"""Estimate missing receipts and immediate writes before changing directories."""
from reproduction.shadow_receipts import ShadowTier, tag


def quote(target, directory, hot, code):
    available = {code}
    available.update(map(tag, hot))
    absent = set(target).difference(directory)
    gaps = len(absent - available)
    return gaps, len(absent) - gaps


class CostTier(ShadowTier):
    def __init__(self, *, stream, principal, mode, price_writes=False):
        self.price_writes = price_writes
        super().__init__(stream=stream, principal=principal, mode=mode, warm=True)

    def _reset_models(self):
        super()._reset_models()
        self.estimated_gaps = self.estimated_writes = 0
        self.switch_writes = self.advantages = self.quotes = 0

    def _choose(self, code, outcomes):
        other = 1 - self.leader
        if outcomes[self.leader][0] or not outcomes[other][0]:
            return self.leader
        lead = self.models[other].hits - self.models[self.leader].hits
        if lead <= 0:
            return self.leader
        self.quotes += 1
        gaps, writes = quote(self.models[other].codes, self._shelf.directory, self._hot, code)
        minimum = max(1, gaps + writes) if self.price_writes else gaps + 1
        if lead < minimum:
            return self.leader
        self.advantages += lead
        self.estimated_gaps += gaps
        self.estimated_writes += writes
        return other

    def _remember(self, key, result, cold):
        before = self._shelf.writes
        previous = self.leader
        super()._remember(key, result, cold)
        if previous != self.leader:
            self.switch_writes += self._shelf.writes - before
