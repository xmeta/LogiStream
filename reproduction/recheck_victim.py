"""Always retain decided requests, varying only which old receipt leaves."""
from reproduction.recheck_bypass import Bank


class VictimBank(Bank):
    def __init__(self, *, stream, principal, mode, policy):
        if type(policy) is not str or policy not in ("second_newest", "newest"):
            raise ValueError("victim policy")
        super().__init__(stream=stream, principal=principal, mode=mode, policy="lru")
        self._policy = policy
        self._advanced = False

    def clear(self):
        super().clear()
        self._advanced = False

    def _retain(self, key, lane, hit):
        entries = self._entries
        if len(entries) == 4:
            oldest = next(iter(entries))
            if hit:
                self._advanced = key == oldest
            elif self._advanced:
                # The previous request advanced the head. Protect it once.
                victim = reversed(entries)
                newest = next(victim)
                del entries[newest if self._policy == "newest" else next(victim)]
                self._advanced = False
            else:
                del entries[oldest]
                self._advanced = True
        if hit:
            del entries[key]
        entries[key] = lane
