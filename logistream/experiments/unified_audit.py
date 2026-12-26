"""One audit cache with separately switchable retention, format and sharing.

Every switch reuses the published method it names. Nothing here decides an
answer: rows are certified by BudgetRows and compared by check_evidence.
"""
from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.proof_budget import BudgetRows, PrefixRows
from logistream.experiments.shared_suffix import SuffixRows
from logistream.experiments.branch_suffix import BranchRows, RepeatedForkRows

RETENTION = ("flush", "lru", "demand", "grace", "auto", "repeat", "gds")
FORMAT = ("flat", "compact", "prefix")
SHARING = ("none", "single", "binary", "repeatfork")
_HORIZON = {"demand": 1, "grace": 2}


class UnifiedRows(RepeatedForkRows):
    """All combinations use the same payload byte cap and the same row limit.

    demand, grace and auto are ports of the generation rules in adaptive_audit
    and retention_control. A generation ends at the first update after a query.
    Here a row unused for longer than the horizon is dropped from the common
    LRU, and changed sources are tracked by the ledger rather than per
    generation, so times can differ from the originals.
    """

    MAX_LAG = 3

    def __init__(self, budget, *, retention="lru", form="compact", sharing="single"):
        if retention not in RETENTION or form not in FORMAT or sharing not in SHARING:
            raise ValueError("unknown component")
        # The sharing classes fix the LRU policy in their own constructors.
        BudgetRows.__init__(self, budget, compact=form != "flat",
                            policy=retention if retention in ("repeat", "gds") else "lru")
        self.share = self.fused = self.split = True
        self.delegated = self.direct = self.forks = self.tails = 0
        self._pairs, self._blocked = {}, set()
        self.retention, self.form, self.sharing = retention, form, sharing
        self._generational = retention in ("demand", "grace", "auto")
        self._now = set()
        self._past = []  # roots of completed generations, newest first

    def _lag(self):
        """Same quarter-of-work rule as ControlledRows._choose."""
        weights = {x: 1 + len(self.trees[x].paths) for x in self._now if x in self.trees}
        total = sum(weights.values())
        for lag, roots in enumerate(self._past, 1):
            overlap = roots.intersection(weights)
            if overlap and 4 * sum(weights[x] for x in overlap) >= total:
                return lag
        return 0

    def _rotate(self):
        horizon = _HORIZON.get(self.retention)
        if horizon is None:
            horizon = self._lag()
        self._past.insert(0, frozenset(self._now))
        del self._past[self.MAX_LAG:]
        self._now.clear()
        keep = frozenset().union(*self._past[:horizon])
        for root in [x for x in self.trees if x not in keep]:
            self.used -= self.trees.pop(root).size

    def update(self, slot, assertion):
        if self.retention == "flush":
            if self.trees:
                self.trees.clear()
                self.used = 0
        elif self._now:
            self._rotate()
        super().update(slot, assertion)

    def _checked_path(self, root, target):
        if self._generational:
            self._now.add(root)
        return super()._checked_path(root, target)

    def _path(self, paths, root, target):
        if self.form == "prefix":
            return PrefixRows._path(self, paths, root, target)
        return super()._path(paths, root, target)

    def _allow(self, root, edges):
        return self.sharing == "binary" or super()._allow(root, edges)

    def ask(self, root, target):
        degree = len(self._edges.get(root, ()))
        if degree == 1 and self.sharing != "none":
            return SuffixRows.ask(self, root, target)
        if degree == 2 and self.sharing == "binary":
            return BranchRows.ask(self, root, target)
        if degree == 2 and self.sharing == "repeatfork":
            return RepeatedForkRows.ask(self, root, target)
        return BudgetRows.ask(self, root, target)


class UnifiedAudit(IncrementalAudit):
    """Unchanged advance/verify contract over the switchable cache."""

    def __init__(self, budget, **components):
        self._reference = UnifiedRows(budget, **components)
        self._ready = True
