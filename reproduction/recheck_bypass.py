"""Compare four-slot admission policies under the same r5 scope guards."""
from reproduction.cellxgene_recheck_selector_dev import RecheckSelector, _exact_key


class Bank:
    """Serial, stream-local bank. A routing hit always goes through r5."""
    def __init__(self, *, stream, principal, mode, policy):
        if type(policy) is not str or policy not in ("lru", "consecutive", "alternate"):
            raise ValueError("policy")
        self._scope = dict(stream=stream, principal=principal, mode=mode)
        self._policy = policy
        self._empty = RecheckSelector(**self._scope)
        self._entries = {}
        self._skipped = False

    def clear(self):
        self._entries.clear()
        self._empty = None
        self._skipped = False

    def step(self, case, cap, *, stream, principal):
        # Clear all lanes on a scope mismatch, abstention or exception.
        committed = False
        try:
            key = _exact_key(case)
            lane = self._entries.pop(key, None)
            hit = lane is not None
            if not hit:
                lane = self._empty or RecheckSelector(**self._scope)
                self._empty = None
            result = lane.step(case, cap, stream=stream, principal=principal)
            if key is None or result.decision.status == "UNKNOWN":
                return result
            if hit:
                if self._policy == "consecutive":
                    self._skipped = False
            elif len(self._entries) == 4:
                if self._policy != "lru" and not self._skipped:
                    # Do not retain the fifth receipt or its input key.
                    self._skipped = True
                    committed = True
                    return result
                self._skipped = False
                del self._entries[next(iter(self._entries))]
            self._entries[key] = lane
            committed = True
            return result
        finally:
            if not committed:
                self.clear()
