"""Cross-root reuse when the first positive step is forced."""
from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.proof_budget import BudgetRows
from logistream.experiments.revision_forest import Evidence


class SuffixRows(BudgetRows):
    def __init__(self, budget, *, share=True, fused=True):
        super().__init__(budget)
        self.share = share
        self.fused = fused
        self.delegated = self.direct = 0

    def ask(self, root, target):
        edges = self._edges.get(root)
        if not edges or len(edges) != 1:
            return super().ask(root, target)
        pivot, first = next(iter(edges.items()))
        if pivot == target:
            self.direct += 1
            path = (first,)
        elif self.share and pivot != root:
            # Exactly one hop of delegation, even on cycles. The underlying
            # row is validated at the current version by BudgetRows.
            self.delegated += 1
            tail = (self._checked_path(pivot, target) if self.fused
                    else super().ask(pivot, target).path)
            path = (first,) + tail if tail else ()
        else:
            return super().ask(root, target)
        query = root, target
        return Evidence(self.tip, query, path, self._objections.get(query))


class SuffixAudit(IncrementalAudit):
    def __init__(self, budget, *, share=True, fused=True):
        self._reference = SuffixRows(budget, share=share, fused=fused)
        self._ready = True
