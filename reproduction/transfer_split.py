"""Hold part of both directories during an unresolved change."""
from reproduction.evidence_spill import SLOTS, tag
from reproduction.shadow_receipts import Shadow, DirectoryTier


def share(old, new):
    """Keep common codes, then alternate exclusive codes in FIFO order."""
    target = set(old).intersection(new)
    rest = [[x for x in codes if x not in target] for codes in (old, new)]
    for i in range(SLOTS):
        for codes in rest:
            if i < len(codes) and len(target) < SLOTS:
                target.add(codes[i])
    return target


class SplitTier(DirectoryTier):
    """One physical shelf. A challenger must sustain a full shelf of wins."""
    def __init__(self, **kwargs):
        super().__init__(**kwargs, policy="index")
        self._ghosts = bytearray()
        self._reset()

    def _reset(self):
        self.models = (Shadow(False), Shadow(True))
        self.leader = self.streak = self.switches = 0

    def clear(self):
        super().clear()
        self._reset()

    def _apply(self, code, outcomes, decision, actual):
        other = 1 - self.leader
        was_split = bool(self.streak)
        if outcomes[self.leader][0] != outcomes[other][0]:
            if outcomes[self.leader][0]:
                self.streak = 0
            elif self.streak or self.models[other].hits > self.models[self.leader].hits:
                self.streak += 1
                if self.streak > SLOTS:
                    self.leader = other
                    self.switches += 1
                    self.streak = 0
        target = self.models[self.leader].codes
        if self.streak:
            target = share(target, self.models[other].codes)
        if outcomes[self.leader][1] or was_split != bool(self.streak):
            for saved, lane in self._hot.items():
                self._place(tag(saved), lane._receipt, target)
                if not self._shelf.count:
                    return
        self._place(code, decision, target)
