"""Live record index for the trusted, immutable tuple inputs of revision_forest."""
from logistream.experiments.revision_forest import Memory


class IndexedMemory(Memory):
    def __init__(self):
        super().__init__("flush")
        self.live = {}

    def update(self, slot, assertion):
        old = self.active.get(slot)
        super().update(slot, assertion)
        if old is not None:
            del self.live[old[1]]
        if assertion is not None:
            self.live[len(self.history)] = (self.history[-1], slot, assertion)

    def _fact(self, n):
        if type(n) is not int or not 1 <= n <= len(self.history):
            return None
        record = self.live.get(n)
        if record is None:
            return None
        raw, slot, fact = record
        if self.history[n - 1] != raw or self.active.get(slot) != (fact, n):
            return None
        return fact

    def check_evidence(self, answer, query):
        """As in the baseline, absence is scored separately by the oracle."""
        if answer.tip != self.tip or answer.query != query:
            return False
        x, target = query
        for n in answer.path:
            fact = self._fact(n)
            if not fact or fact[0] or fact[1] != x:
                return False
            x = fact[2]
        if answer.path and x != target:
            return False
        return answer.objection is None or self._fact(answer.objection) == (True, *query)
