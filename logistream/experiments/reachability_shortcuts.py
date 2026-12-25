"""Experimental shortcuts for trusted, single-writer, positive-length reachability."""
from logistream.experiments.revision_forest import Evidence
from logistream.experiments.versioned_rows import SparseSupports


class Gate(SparseSupports):
    """Count live positive records, including duplicate supports, per target."""

    def __init__(self):
        super().__init__()
        self.incoming = {}
        self.direct = self.empty = 0

    def _index(self, fact, n, insert):
        super()._index(fact, n, insert)
        neg, _, y = fact
        if not neg:
            d = self.incoming
            k = d.get(y, 0) + (1 if insert else -1)
            if k < 0:
                raise ValueError("index drift")
            if k:
                d[y] = k
            else:
                del d[y]

    def ask(self, root, target):
        if target not in self.incoming:
            path = ()
            self.empty += 1
        else:
            n = self._edges.get(root, {}).get(target)
            if n is None:
                return super().ask(root, target)
            path = (n,)
            self.direct += 1
        q = root, target
        return Evidence(self.tip, q, path, self._objections.get(q))
