"""Independent day table for the fixed March 2024 #90 stream."""
import unittest
from dataclasses import replace

from logistream.core.gkr import Fact, Result, Retraction, Store, evaluate
from reproduction.gkr_view_dev import GRID, affected, batches, day, read, run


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

    def test_future_rule_after_withdrawal_invalidates_direct_fallback(self):
        initial, *_, delta = batches()
        observed = Fact("observed", "p", day(1), "UTC", "report", "Reported",
                        "age", 23, day(1))
        withdrawn = Retraction("withdraw", "*", day(2), "UTC", "audit", "Observed", "v1")
        prefix = initial + (observed, withdrawn)
        store = Store()
        for row in prefix:
            store.append(row)
        cells = {q: evaluate(store, q) for q in GRID}
        # Independent table: v1 is gone and v2 is known but not yet effective.
        early = [q for q in GRID if q.entity == "p" and q.t_valid < day(3)
                 and q.t_known == day(6)]
        self.assertEqual(len(early), 2)
        for q in early:
            self.assertEqual(cells[q], Result("VALUE", 23, deps=("withdraw", "observed"),
                                              trust="Reported", kind="BaseHistorical"))
        store.append(delta[0])
        for q in affected(prefix, delta):
            cells[q] = evaluate(store, q)
        for q in early:
            self.assertEqual(cells[q], Result("UNKNOWN", reason="no rule version effective at "
                                              + q.t_valid.isoformat(), deps=("withdraw",)))
        self.assertEqual(cells, {q: evaluate(store, q) for q in GRID})

    def test_same_value_exception_refreshes_only_cells_with_new_origin(self):
        initial, late, correction, (hypothesis,), _, _ = batches()
        prefix = initial + late + correction
        # Keep the fixed interval and arrival, but use an observed exception
        # whose age matches the birth-based answer throughout that interval.
        exception = replace(hypothesis, status="Observed", value=22)
        store = Store()
        for row in prefix:
            store.append(row)
        previous = {q: evaluate(store, q) for q in GRID}

        dirty = affected(prefix, (exception,))
        self.assertEqual({(q.entity, q.t_valid.day, q.t_known.day) for q in dirty}, {
            ("p", 2, 4), ("p", 2, 5), ("p", 2, 6),
            ("p", 3, 4), ("p", 3, 5), ("p", 3, 6),
        })
        store.append(exception)
        current = dict(previous)
        for q in dirty:
            current[q] = evaluate(store, q)
        self.assertEqual(current, {q: evaluate(store, q) for q in GRID})

        for q in GRID:
            with self.subTest(q=q):
                if q not in dirty:
                    self.assertEqual(current[q], previous[q])
                    continue
                rule = ("v1", 1)
                self.assertEqual(previous[q], Result("VALUE", 22, deps=("v1", "undo", "fixed"),
                                                     rule=rule, trust="Inferred"))
                self.assertEqual(current[q], Result("VALUE", 22, deps=("v1", "x"),
                                                    rule=rule, trust="Inferred"))
        self.assertEqual(tuple(store.log), prefix + (exception,))

    def test_prefix_identity(self):
        a = next(batches())
        view = a, {GRID[0]: table(1, GRID[0])}
        self.assertEqual(read(view, a, GRID[0]), table(1, GRID[0]))
        self.assertIsNone(read(view, next(batches()), GRID[0]))
