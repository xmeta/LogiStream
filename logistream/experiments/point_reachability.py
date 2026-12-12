"""Point queries in the synthetic single-writer revision experiment."""
from collections import defaultdict

from logistream.experiments.revision_forest import Evidence, Memory


class PointMemory(Memory):
    def __init__(self, route):
        if route not in ("early", "both"):
            raise ValueError(route)
        super().__init__("fresh")
        self.incoming = defaultdict(set) if route == "both" else None

    def _change(self, x, y, insert):
        super()._change(x, y, insert)
        if self.incoming is not None:
            if insert:
                self.incoming[y].add(x)
            else:
                self.incoming[y].remove(x)
                if not self.incoming[y]:
                    del self.incoming[y]

    def _path(self, source, target):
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
        return ()

    def ask(self, root, target):
        objections = self.support.get((True, root, target), ())
        return Evidence(self.tip, (root, target), self._path(root, target),
                        next(iter(objections), None))
