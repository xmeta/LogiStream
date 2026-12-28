"""Development-only bounded writes and local switching on observed reuse."""
from reproduction.evidence_spill import EMPTY, SLOTS, tag
from reproduction.shadow_receipts import ShadowTier


class BudgetTier(ShadowTier):
    def __init__(self, *, stream, principal, mode, policy, budget):
        if policy not in ("warm", "local", "ninth", "guard"):
            raise ValueError("policy")
        if type(budget) is not int or budget < 0:
            raise ValueError("budget")
        self.policy = policy
        self.budget = budget
        self.attempts = 0
        super().__init__(stream=stream, principal=principal, mode=mode, warm=True)

    def _reset_models(self):
        super()._reset_models()
        self.ninth = EMPTY
        self.early = self.behind = 0

    def _place(self, code, receipt, target):
        if self.attempts >= self.budget or code not in target or code in self._shelf.directory:
            return
        self.attempts += 1
        super()._place(code, receipt, target)

    def _remember(self, key, result, cold):
        # The superclass chooses before this eviction takes effect.
        evicted = self.ninth
        if (self.policy in ("ninth", "guard") and len(self._hot) == self.limit
                and len(self._ghosts) == SLOTS - self.limit
                and tag(key) not in self._ghosts):
            evicted = self._ghosts[0]
        super()._remember(key, result, cold)
        self.ninth = evicted

    def _choose(self, code, outcomes):
        if self.policy == "warm":
            return super()._choose(code, outcomes)
        old, other = self.leader, 1 - self.leader
        if outcomes[old][0]:
            return old
        if not outcomes[other][0]:
            if (self.policy not in ("ninth", "guard") or code != self.ninth
                    or code in self.models[old].codes or code not in self.models[other].codes):
                return old
            self.early += 1
        elif self.policy == "guard" and other == 1 and self.models[1].hits <= self.models[0].hits:
            return old
        self.behind += self.models[other].hits < self.models[old].hits
        return other
