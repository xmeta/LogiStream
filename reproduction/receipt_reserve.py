"""Opt-in restoration of a complete physical receipt set."""
from reproduction.evidence_spill import SLOTS, tag
from reproduction.receipt_budget import BudgetTier


class ReserveTier(BudgetTier):
    def __init__(self, *, stream, principal, mode, budget, reserve=True, qualify=False):
        self.qualify = qualify
        self.reserve = reserve
        super().__init__(stream=stream, principal=principal, mode=mode,
                         policy="guard", budget=budget)

    def _reset_models(self):
        super()._reset_models()
        self.home = b""
        self.seen = 0
        self.returning = False
        self.blocked = self.restored = 0

    @property
    def debt(self):
        return sum(c not in self._shelf.directory for c in self.home)

    def _remember(self, key, result, cold):
        # A failed check or file reset invalidates the old restoration promise.
        if self._shelf.count != SLOTS or (cold is not None and result.full_calls):
            self.home = b""
            if not self._shelf.count or (cold is not None and result.full_calls):
                self.seen = 0
        code = tag(key)
        if self.qualify and not self.home and cold is not None and not result.full_calls:
            self.seen |= 1 << self._shelf.directory.index(code)
            if self.seen == (1 << SLOTS) - 1:
                self.home = bytes(self._shelf.directory)
        self.returning = code in self.home
        super()._remember(key, result, cold)
        # Includes a RAM hit: only a newly checked receipt can restore a slot.
        if self.returning and self.home:
            before = self._shelf.writes
            super()._place(code, result.decision, self.home)
            self.restored += self._shelf.writes - before
            if not self._shelf.count:
                self.home = b""

    def _place(self, code, receipt, target):
        shelf = self._shelf
        if self.returning or code in self.home or code not in target or code in shelf.directory:
            return
        if self.home and self.reserve:
            victim = next(c for c in shelf.directory if c not in target)
            if self.attempts + 1 + self.debt + int(victim in self.home) > self.budget:
                self.blocked += 1
                return
        writes = shelf.writes
        super()._place(code, receipt, target)
        if self.qualify and shelf.writes != writes:
            self.seen &= ~(1 << ((shelf.cursor - 1) % SLOTS))
        if not self.qualify and not self.home and shelf.count == SLOTS:
            self.home = bytes(shelf.directory)
        elif not shelf.count:
            self.home = b""
            self.seen = 0
