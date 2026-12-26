"""Two virtual receipt directories, one physical file. Development only."""
from reproduction.evidence_spill import SLOTS, Tier, tag


class Shadow:
    """FIFO of input codes only. No receipts, bindings, or decisions."""
    __slots__ = ("codes", "refill", "remaining", "hits")

    def __init__(self, refill):
        self.codes = bytearray()
        self.refill = refill
        self.remaining = self.hits = 0

    def advance(self, code, repeat, hot):
        if code in self.codes:
            self.hits += 1
            if self.refill:
                self.remaining = SLOTS
            return True, False
        if self.remaining:
            self.remaining -= 1
            if not self.remaining:
                self.codes.clear()
        seed = not self.codes
        if seed:
            self.codes.extend(map(tag, hot))
        if len(self.codes) < SLOTS or repeat:
            if len(self.codes) == SLOTS:
                del self.codes[0]
            self.codes.append(code)
        return False, seed


class DirectoryTier(Tier):
    """Share only placement and tracking, never a predicted decision."""
    def _place(self, code, receipt, target):
        shelf = self._shelf
        if code not in target or code in shelf.directory:
            return
        if shelf.count == SLOTS:
            # With a missing target code, at least one physical slot is extra.
            shelf.cursor = next(i for i, v in enumerate(shelf.directory) if v not in target)
        shelf.put(code, receipt)

    def _remember(self, key, result, cold):
        if cold is not None and result.full_calls:
            # A failed candidate must not cause repeated charged failures.
            self._shelf.clear()
        if len(self._hot) < self.limit:
            return
        code = tag(key)
        repeat = code in self._ghosts
        if repeat:
            self._ghosts.remove(code)
        elif len(self._ghosts) == SLOTS - self.limit:
            del self._ghosts[0]
        self._ghosts.append(tag(next(iter(self._hot))))

        outcomes = [m.advance(code, repeat, self._hot) for m in self.models]
        actual = cold is not None and not result.full_calls
        self.promotions += actual
        self._apply(code, outcomes, result.decision, actual)


class ShadowTier(DirectoryTier):
    """A fixed threshold selects a leader using only past requests."""
    def __init__(self, *, stream, principal, mode, threshold=0, margin=0, warm=False):
        if type(threshold) is not int:
            raise ValueError("integer threshold required")
        if type(margin) is not int or margin < 0:
            raise ValueError("nonnegative margin required")
        self.warm = warm
        self.margin = margin
        super().__init__(stream=stream, principal=principal, mode=mode, policy="index")
        self.threshold = threshold
        self._ghosts = bytearray()
        self._reset_models()

    def _reset_models(self):
        self.gaps = 0
        self.start_promotions = self.promotions
        self.models = (Shadow(False), Shadow(True))
        self.leader = int(self.threshold < 0)
        self.switches = self.selected = self.missed = self.bonus = 0

    def clear(self):
        super().clear()
        self._reset_models()

    def _apply(self, code, outcomes, decision, actual):
        # Credit the old leader for this request before changing policy.
        predicted = outcomes[self.leader][0]
        self.selected += predicted
        self.missed += predicted and not actual
        self.bonus += actual and not predicted
        future = self._choose(code, outcomes)
        switched = future != self.leader
        self.switches += switched
        self.leader = future

        target = self.models[future].codes
        if outcomes[future][1] or (switched and self.warm):
            for saved, lane in self._hot.items():
                self._place(tag(saved), lane._receipt, target)
                if not self._shelf.count:
                    return
        # Never materialize a virtual hit without a real checked answer.
        self._place(code, decision, target)
        if switched:
            self.gaps += sum(c not in self._shelf.directory for c in target)

    def _choose(self, code, outcomes):
        lead = self.models[1].hits - self.models[0].hits - self.threshold
        future = self.leader
        if not self.margin or abs(lead) >= self.margin:
            future = int(lead > 0)
        return future
