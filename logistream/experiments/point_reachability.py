"""Point queries in the synthetic single-writer revision experiment."""
from collections import defaultdict

from logistream.experiments.revision_forest import Evidence, Memory


class PointMemory(Memory):
    def __init__(self, route):
        if route not in ("early", "both", "filtered"):
            raise ValueError(route)
        super().__init__("fresh")
        self.incoming = defaultdict(set) if route != "early" else None
        self.components = {} if route == "filtered" else None
        self.sizes = {}

    def _root(self, x):
        # Root values are None. Queries never allocate for isolated vertices.
        parent = self.components
        while parent.get(x) is not None:
            y = parent[x]
            if parent[y] is not None:
                parent[x] = parent[y]
            x = parent[x]
        return x

    def _change(self, x, y, insert):
        super()._change(x, y, insert)
        # Ignoring deletions can only lose pruning opportunities.
        if insert and self.components is not None:
            a, b = self._root(x), self._root(y)
            if a != b:
                parent = self.components
                if self.sizes.get(a, 1) < self.sizes.get(b, 1):
                    a, b = b, a
                parent[a] = None
                self.sizes[a] = self.sizes.get(a, 1) + self.sizes.pop(b, 1)
                parent[b] = a
        if self.incoming is not None:
            if insert:
                self.incoming[y].add(x)
            else:
                self.incoming[y].remove(x)
                if not self.incoming[y]:
                    del self.incoming[y]

    def _path(self, source, target):
        if self.components is not None and self._root(source) != self._root(target):
            return ()
        pred, succ = {source: None}, {target: None}
        left, right = [source], [target]
        while left and right:
            reverse = self.incoming is not None and len(right) < len(left)
            if reverse:
                layer, edges, own, other = right, self.incoming, succ, pred
            else:
                layer, edges, own, other = left, self.out, pred, succ
            following = []
            for u in layer:
                for v in edges.get(u, ()):
                    # Join across an edge even when source == target.
                    if v in other:
                        x, y = (v, u) if reverse else (u, v)
                        path = [(x, y)]
                        while x != source:
                            path.append((pred[x], x))
                            x = pred[x]
                        path.reverse()
                        while y != target:
                            path.append((y, succ[y]))
                            y = succ[y]
                        return tuple(next(iter(self.support[False, a, b])) for a, b in path)
                    if v not in own:
                        own[v] = u
                        following.append(v)
            if reverse:
                right = following
            else:
                left = following
        return self._miss(pred, succ, not left)

    def _miss(self, pred, succ, forward):
        return ()

    def ask(self, root, target):
        objections = self.support.get((True, root, target), ())
        return Evidence(self.tip, (root, target), self._path(root, target),
                        next(iter(objections), None))
