"""Independent day table for the fixed March 2024 #90 stream."""
import unittest
from dataclasses import replace

from logistream.core.gkr import Result
from reproduction.gkr_view_dev import GRID, affected, batches, read, run


def table(step, q):
    v, k = q.t_valid.day, min(step, q.t_known.day)
    version = 2 if k == 6 and v >= 3 else 1
    rid = "v%d" % version
    rule = (rid, version)
    deps = (rid,)
    if q.entity == "q":
        value = (23, 23, 24, 24, 24)[v - 1]
        deps += ("bq",)
    elif k == 1:
        return Result("UNKNOWN", reason="no birth_date known for " + str(q.t_valid),
                      deps=deps, rule=rule)
    elif k == 2:
        value = (22, 22, 23, 23, 23)[v - 1]
        deps += ("bp",)
    elif k == 4 and v in (2, 3):
        return Result("CONDITIONAL", 99, assumptions=("hypothetical input x",),
                      deps=deps + ("x",), rule=rule, trust="Hypothesis")
    else:
        if k >= 5 and v in (2, 3):
            deps += ("drop",)
        deps += ("undo", "fixed")
        value = (22, 22, 22, 23, 23)[v - 1]
    return Result("VALUE", value, deps=deps, rule=rule, trust="Inferred")


class GkrViewDev(unittest.TestCase):
    def test_all_prefixes(self):
        def check(step, cells):
            self.assertEqual(cells, {q: table(step, q) for q in GRID})
        self.assertEqual(run(check)[0], [(60, 60, 60), (25, 25, 25), (20, 20, 4),
                                         (6, 6, 6), (4, 4, 4), (6, 6, 0)])

    def test_conservative_fallback(self):
        initial, late, correction, _, _, _ = batches()
        for row in (replace(late[0], tz="UTC+09:00"),
                    replace(correction[0], entity="*", target="v1"),
                    replace(late[0], attribute="other")):
            self.assertEqual(affected(initial, (row,)), set(GRID))

    def test_prefix_identity(self):
        a = next(batches())
        view = a, {GRID[0]: table(1, GRID[0])}
        self.assertEqual(read(view, a, GRID[0]), table(1, GRID[0]))
        self.assertIsNone(read(view, next(batches()), GRID[0]))
