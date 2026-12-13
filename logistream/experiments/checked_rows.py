"""Single-writer experiment. All changes must go through update()."""
from logistream.experiments.indexed_memory import IndexedMemory
from logistream.experiments.revision_forest import Evidence, explore


class CachedMemory(IndexedMemory):
    """Save paths, but keep the per-answer witness check of IndexedMemory."""

    def _row(self, root):
        paths = {}
        for y, x in explore(self.out, root).items():
            n = next(iter(self.support[False, x, y]))
            paths[y] = (() if x == root else paths[x]) + (n,)
        return paths

    def ask(self, root, target):
        paths = self.trees.get(root)
        if paths is None:
            paths = self._row(root)
            self.trees[root] = paths
        objections = self.support.get((True, root, target), ())
        return Evidence(self.tip, (root, target), paths.get(target, ()),
                        next(iter(objections), None))


class SharedMemory(IndexedMemory):
    """Certify a complete row on first use, including non-reachability."""

    def __init__(self):
        super().__init__()
        self._edges = None
        self._objections = {}

    def update(self, slot, assertion):
        # Parent invalidates all rows, even on duplicates or empty withdrawals.
        self._edges = None
        self._objections.clear()
        super().update(slot, assertion)

    def _prepare(self):
        # Independent of the search adjacency and its support index.
        edges, objections = {}, {}
        for slot, (fact, n) in self.active.items():
            if self._fact(n) != fact or self.live[n][1] != slot:
                raise ValueError("inconsistent active record")
            negative, x, y = fact
            if negative:
                objections.setdefault((x, y), n)
            else:
                edges.setdefault(x, {}).setdefault(y, n)
        self._objections = objections
        self._edges = edges

    def _certify(self, root):
        paths = self._build(root)
        self.trees[root] = paths
        return paths

    def _build(self, root):
        if self._edges is None:
            self._prepare()
        paths = {}
        # A parent must be the root or already certified. A cycle back to
        # root proves positive-length self-reachability, never a zero hop.
        for y, x in explore(self.out, root).items():
            n = self._edges.get(x, {}).get(y)
            if n is None or (x != root and x not in paths):
                raise ValueError("unjustified edge")
            paths[y] = (() if x == root else paths[x]) + (n,)
        # Every first step and every extension must be represented.
        for x in (root, *paths):
            for y in self._edges.get(x, ()):
                if y not in paths:
                    raise ValueError("incomplete row")
        return paths

    def ask(self, root, target):
        paths = self.trees.get(root)
        if paths is None:
            paths = self._certify(root)
        q = root, target
        return Evidence(self.tip, q, paths.get(target, ()), self._objections.get(q))

    def check_evidence(self, answer, query):
        """External evidence must be canonical, including empty fields."""
        if (type(answer) is not Evidence or type(answer.tip) is not bytes
                or answer.tip != self.tip or type(answer.query) is not tuple
                or answer.query != query or any(type(v) is not int for v in answer.query)
                or type(answer.path) is not tuple or any(type(n) is not int for n in answer.path)
                or (answer.objection is not None and type(answer.objection) is not int)):
            return False
        return answer == self.ask(*query)
