"""Share both successor rows at binary forks without changing BFS evidence."""
from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.revision_forest import Evidence
from logistream.experiments.shared_suffix import SuffixRows


class BranchRows(SuffixRows):
    def __init__(self, budget, *, split=True):
        super().__init__(budget)
        self.split = split
        self.forks = self.tails = 0

    def _allow(self, root, edges):
        return self.split

    def ask(self, root, target):
        edges = self._edges.get(root)
        if not edges or len(edges) != 2:
            return super().ask(root, target)
        if target in edges:
            self.direct += 1
            path = (edges[target],)
        elif not self._allow(root, edges):
            return super().ask(root, target)
        else:
            self.forks += 1
            best = ()
            # Match explore's neighbor order, including ties after updates.
            # Never recurse into another split. A self-loop cannot improve
            # a shortest path after the direct target check above.
            for pivot in self.out[root]:
                if pivot == root:
                    continue
                self.tails += 1
                tail = self._checked_path(pivot, target)
                if tail and (not best or len(tail) < len(best)):
                    best, first = tail, edges[pivot]
                    if len(best) == 1:
                        break
            path = (first,) + best if best else ()
        q = root, target
        return Evidence(self.tip, q, path, self._objections.get(q))


class BranchAudit(IncrementalAudit):
    def __init__(self, budget, *, split=True):
        self._reference = BranchRows(budget, split=split)
        self._ready = True


class RepeatedForkRows(BranchRows):
    """Admit pairs seen at distinct roots. Hints never certify a path."""

    def __init__(self, budget):
        super().__init__(budget)
        self._pairs = {}
        self._blocked = set()

    def _allow(self, root, edges):
        pair = frozenset(edges)
        if pair in self._blocked:
            return False
        if pair not in self._pairs:
            if len(self._pairs) == self.LIMIT:
                oldest = next(iter(self._pairs))
                del self._pairs[oldest]
                self._blocked.discard(oldest)
            self._pairs[pair] = root
            return False
        if self._pairs[pair] == root:
            return False
        self._pairs[pair] = None
        return True

    def ask(self, root, target):
        before = self.oversize
        count = self.forks
        answer = super().ask(root, target)
        if self.forks != count and self.oversize != before:
            self._blocked.add(frozenset(self._edges[root]))
        return answer


class RepeatedForkAudit(IncrementalAudit):
    def __init__(self, budget):
        self._reference = RepeatedForkRows(budget)
        self._ready = True
