import unittest
from dataclasses import replace
from unittest.mock import patch

from logistream.core.gkr import Context, Fact, Query, Result, Store, evaluate
from reproduction.gkr_route_dev import Request, route
from reproduction.gkr_view_dev import GRID, batches, day
from tests.test_gkr_view_dev import table


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.stream = tuple(batches())
        self.append(0, 1, 2, 3)
        self.q = Query("p", "age", day(3), day(6), Context("UTC"))
        self.r = Request(self.q, 10000, True)

    def append(self, *indices):
        for i in indices:
            for record in self.stream[i]:
                self.store.append(record)

    def test_break_even_and_guard(self):
        # Q=2 ties (common 4 + 8); Q=3 memo 5+2+4+3 vs direct 5+12.
        for n, path, cost, calls in ((1, "direct", 7, 1), (2, "direct", 12, 2),
                                     (3, "memo", 14, 1)):
            with patch("reproduction.gkr_route_dev.evaluate", wraps=evaluate) as spy:
                batch = (self.r,) * n
                self.assertEqual(route(self.store, batch, cost),
                                 (path, cost, (table(4, self.q),) * n))
                refused, needed, answers = route(self.store, batch, cost - 1)
                self.assertEqual((refused, needed), ("defer", cost))
                self.assertEqual(answers, (Result("UNKNOWN", reason="route budget"),) * n)
                self.assertEqual(spy.call_count, calls)

    def test_context_key_requires_plain_strings(self):
        class Text(str):
            __hash__ = None

        for ctx in (Context("UTC", calendar=Text("gregorian")),
                    Context("UTC", leap_birthday=Text("feb28"))):
            q = replace(self.q, context=ctx)
            self.assertEqual(evaluate(self.store, q), table(4, self.q))
            with self.assertRaisesRegex(ValueError, "invalid dev context key"):
                replace(self.r, query=q)

    def test_exact_keys(self):
        batch = (self.r, replace(self.r, allow_conditional=False), replace(self.r, scans=0),
                 *(replace(self.r, query=replace(self.q, **change)) for change in
                   (dict(t_known=day(2)), dict(t_valid=day(4)), dict(entity="q"),
                    dict(context=Context("UTC+01:00")), dict(attribute="birth_date"))))
        expected = tuple(evaluate(self.store, r.query, r.scans) if r.allow_conditional
                         else Result("UNKNOWN", reason="conditional result withheld") for r in batch)
        self.assertEqual([a.status for a in expected],
                         ["CONDITIONAL", "UNKNOWN", "UNKNOWN", "VALUE", "VALUE", "VALUE",
                          "UNKNOWN", "VALUE"])
        for repeats, name in ((1, "direct"), (4, "memo")):
            path, _, answers = route(self.store, batch * repeats, 999)
            self.assertEqual((path, answers), (name, expected * repeats))

    def test_capacity_and_all_versions(self):
        store = Store()
        for step, delta in enumerate(self.stream, 1):
            for row in delta:
                store.append(row)
            for width, expected in ((8, "memo"), (9, "direct")):
                qs = GRID[12:12 + width]
                requests = tuple(Request(q, 10000, True) for q in qs) * 4
                path, _, out = route(store, requests, 999)
                self.assertEqual((path, out), (expected, tuple(table(step, q) for q in qs) * 4))

    def test_same_request_across_correction_and_version(self):
        batch = (self.r,) * 4
        for step in (4, 5, 6):
            if step > 4:
                self.append(step - 1)
            self.assertEqual(route(self.store, batch, 999)[2], (table(step, self.q),) * 4)

    def test_same_value_support_change_withholds_both_batch_routes(self):
        valid, known = day(2), day(1)
        query = Query("p", "reading", valid, known, Context("UTC"))
        request = Request(query, 10000, True)
        original = Fact("first", "p", known, "UTC", "observation", "Observed",
                        "reading", 7, valid, kind="DynamicObservation")
        corroboration = replace(original, rid="second", evidence="report", status="Reported")
        before = Result("VALUE", 7, deps=("first",), trust="Observed", kind="DynamicObservation")
        after = replace(before, deps=("first", "second"), trust="Reported")

        for n, path, cost in ((1, "direct", 7), (3, "memo", 14)):
            with self.subTest(path=path):
                store = Store()
                store.append(original)
                batch = (request,) * n
                self.assertEqual(route(store, batch, cost), (path, cost, (before,) * n))

                def changed(source, q, scans):
                    answer = evaluate(source, q, scans)
                    source.append(corroboration)
                    return answer

                # Deliberately change the store after evaluating but before
                # the final pin. Value and status alone cannot detect the drift.
                with patch("reproduction.gkr_route_dev.evaluate", side_effect=changed) as spy:
                    self.assertEqual(route(store, batch, cost), (
                        "defer", None, (Result("UNKNOWN", reason="snapshot changed"),) * n,
                    ))
                    spy.assert_called_once_with(store, query, request.scans)
                self.assertEqual(route(store, batch, cost), (path, cost, (after,) * n))
                self.assertEqual(tuple(store.log), (original, corroboration))

    def test_whole_batch_withheld_on_change(self):
        def changed(store, query, scans):
            answer = evaluate(store, query, scans)
            self.append(4)
            return answer

        with patch("reproduction.gkr_route_dev.evaluate", changed):
            self.assertEqual(route(self.store, (self.r,) * 3, 999),
                             ("defer", None, (Result("UNKNOWN", reason="snapshot changed"),) * 3))
        self.assertEqual(route(None, (self.r,), 999)[0], "defer")
        with self.assertRaises(ValueError):
            replace(self.r, scans=True)
        with self.assertRaises(ValueError):
            replace(self.r, allow_conditional=1)
