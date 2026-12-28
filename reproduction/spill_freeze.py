"""Allow cold reads while limiting writes with a shadow LRU."""
from reproduction.evidence_spill import SLOTS, Tier, tag


class FreezeTier(Tier):
    """Fill once, then require observed reuse before overwriting a slot."""
    def __init__(self, *, stream, principal, mode):
        super().__init__(stream=stream, principal=principal, mode=mode, policy="index")
        self._ghosts = bytearray()
        self.recurrences = 0

    def _remember(self, key, result, cold):
        # Tier has popped a RAM hit, but has not inserted the new lane yet.
        # Only a capacity miss can displace a RAM entry.
        if len(self._hot) < self.limit:
            return
        code = tag(key)
        repeat = code in self._ghosts
        if repeat:
            self._ghosts.remove(code)
            self.recurrences += 1
        elif len(self._ghosts) == SLOTS - self.limit:
            del self._ghosts[0]
        self._ghosts.append(tag(next(iter(self._hot))))

        if not result.full_calls:
            self.promotions += 1
            return
        shelf = self._shelf
        if not shelf.count:
            for saved_key, saved in self._hot.items():
                shelf.put(tag(saved_key), saved._receipt)
                if not shelf.count:
                    return
        if shelf.count < SLOTS or repeat:
            shelf.put(code, result.decision)


class RefillTier(FreezeTier):
    """A successful cold check can fund one replacement of an idle file."""
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._remaining = 0
        self.refills = 0

    def clear(self):
        super().clear()
        self._remaining = 0

    def _remember(self, key, result, cold):
        shelf = self._shelf
        if not shelf.count:
            self._remaining = 0
        if cold is not None and not result.full_calls:
            self._remaining = SLOTS
        elif result.full_calls and self._remaining:
            self._remaining -= 1
            if not self._remaining:
                # Keep the hot lanes and their recency history. The normal
                # bootstrap below writes these four and the new receipt.
                shelf.clear()
                self.refills += 1
        super()._remember(key, result, cold)
