"""Deterministic controls for work weighting, invalidation and retained rows."""
import json

from logistream.experiments.retention_control import ControlledRows
from reproduction.retention_control import AlwaysThree


class CountOnly(ControlledRows):
    def _choose(self):
        for lag, roots in enumerate(self._recent, 1):
            if 4 * len(roots.intersection(self.trees)) >= len(self.trees):
                return lag
        return 0


def probe(factory, *, replace=False, period=1):
    m = factory()
    # A chain makes one shared root expensive. The other 31 roots are isolated.
    for i in range(64):
        m.update(i, (False, i, i + 1))
    retained = []
    rebuilt = 0
    last = 64
    for step in range(48):
        if replace:
            m.update(63, (False, 63, 64))
            last = len(m.history)
        else:
            m.update(64, (False, 100, 101))
        root = step % period
        old_builds = m.builds
        answer = m.ask(root, 64)
        if answer.path != (*range(root+1, 64), last):
            raise ValueError("incorrect chain witness")
        rebuilt += m.builds - old_builds
        for j in range(31):
            if m.ask(200 + 31*step + j, 64).path:
                raise ValueError("isolated root reached chain")
        retained.append(m._size)
    return dict(chain_builds=rebuilt, reuses=m.reused, peak_rows=max(retained))


if __name__ == "__main__":
    for case, options in (("stable", {}), ("replace", {"replace": True}),
                          ("lag3", {"period": 3}), ("lag4", {"period": 4})):
        print(json.dumps(dict(case=case, auto=probe(ControlledRows, **options),
                              count=probe(CountOnly, **options),
                              three=probe(AlwaysThree, **options))))
