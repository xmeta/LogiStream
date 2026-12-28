"""One-sided reachability filters owned by a single pinned-stream verifier."""
from collections import deque

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.proof_budget import BudgetRows
from logistream.experiments.revision_forest import Evidence


def bit(node):
    return 1 << (node % 256)


def closure_masks(out):
    """Least fixed point of positive-length endpoint bits, including cycles."""
    reverse = {}
    masks = {}
    for x, targets in out.items():
        direct = 0
        for y in targets:
            direct |= bit(y)
            reverse.setdefault(y, []).append(x)
        masks[x] = direct
    pending = deque(masks)
    queued = set(masks)
    while pending:
        y = pending.popleft()
        queued.remove(y)
        for x in reverse.get(y, ()):
            extended = masks[x] | masks[y]
            if extended != masks[x]:
                masks[x] = extended
                if x not in queued:
                    pending.append(x)
                    queued.add(x)
    return masks


class MaskRows(BudgetRows):
    """Never infer a positive path from a bit. Fall back to canonical checked rows."""

    def __init__(self, budget, mode):
        if mode not in ("gate", "once", "paired", "demand", "adaptive"):
            raise ValueError("unknown filter policy")
        super().__init__(budget)
        self.mode = mode
        self.incoming = {}
        self.edge_count = 0
        self.masks = None
        self.starts = self.spill = 0
        self.debt = 0
        self.compilations = self.excluded = self.spill_misses = 0
        self.work = 0

    def _change(self, x, y, insert):
        # Called only for a distinct positive edge entering/leaving the graph.
        super()._change(x, y, insert)
        delta = 1 if insert else -1
        self.edge_count += delta
        count = self.incoming.get(y, 0) + delta
        if count:
            self.incoming[y] = count
        else:
            del self.incoming[y]
        if insert and self.masks is not None:
            # Any path not covered by the snapshot must have a first and
            # a last added edge. Its prefix and suffix use only snapshot edges.
            if self.mode in ("paired", "adaptive"):
                self.starts |= bit(x)
            self.spill |= bit(y) | self.masks.get(y, 0)

    def _last_edges(self, root):
        paths = super()._last_edges(root)
        self.work += 1 + len(paths)
        return paths

    def _compile(self):
        self.masks = closure_masks(self._edges)
        self.starts = self.spill = self.debt = 0
        self.compilations += 1

    def _probe(self, root, target):
        if self.mode == "gate":
            return self._checked_path(root, target)
        # Build from the current graph only after earlier misses paid for
        # enough row visits. A fixed policy instead builds at first demand.
        if ((self.masks is None and self.mode in ("once", "paired")) or
                (self.debt >= self.edge_count and
                 (self.masks is None or self.mode == "adaptive"))):
            self._compile()
        spill_only = False
        if self.masks is not None:
            flag = bit(target)
            prior = self.masks.get(root, 0)
            if not prior & flag:
                if not self.spill & flag or (
                        self.mode in ("paired", "adaptive") and
                        not (prior | bit(root)) & self.starts):
                    self.excluded += 1
                    return ()
                spill_only = True
        before = self.work
        path = self._checked_path(root, target)
        if not path and (self.masks is None or spill_only):
            self.debt += self.work - before
            if spill_only:
                self.spill_misses += 1
        return path

    def ask(self, root, target):
        q = root, target
        if target not in self.incoming or root not in self._edges:
            path = ()
        else:
            direct = self._edges[root].get(target)
            path = (direct,) if direct is not None else self._probe(root, target)
        return Evidence(self.tip, q, path, self._objections.get(q))


class MaskAudit(IncrementalAudit):
    """Keep the existing replay, trusted-tip and exact evidence checks."""

    def __init__(self, budget, mode="adaptive"):
        self._reference = MaskRows(budget, mode)
        self._ready = True
