import unittest
from unittest.mock import patch

from logistream.core.gkr import evaluate
from reproduction.gkr_cost_dev import ROUTES, measure
from tests.test_gkr_view_dev import table


class LifecycleTests(unittest.TestCase):
    def test_each_call_and_accounting(self):
        for load, width in (("sparse", 1), ("dense", 60)):
            for route, expected in zip(ROUTES, (12 * width, 360, 121), strict=True):
                with self.subTest(load=load, route=route):
                    calls = []

                    def audited(store, q):
                        result = evaluate(store, q)
                        self.assertEqual(result, table(store.log[-1].known_at.day, q))
                        calls.append(q)
                        return result

                    with patch("reproduction.gkr_cost_dev.evaluate", audited):
                        report = measure(route, load)
                    rows = report["rows"]
                    self.assertEqual(len(rows), 12)
                    self.assertEqual(sum(x["appended"] for x in rows), 8)
                    self.assertEqual([x["history"] for x in rows[::2]], [2, 3, 5, 6, 7, 8])
                    self.assertEqual(sum(x["route_evals"] for x in rows), expected)
                    self.assertEqual(sum(x["check_evals"] for x in rows), 12 * width)
                    self.assertEqual(len(calls), expected + 12 * width)
                    self.assertEqual(sum(x["unknown"] for x in rows), 2 if width == 1 else 110)
                    self.assertEqual(sum(x["stale_rejected"] for x in rows),
                                     0 if route == "demand" else 5 * width)
                    self.assertEqual(rows[4]["phase"], "correction")
                    self.assertEqual(rows[4]["route_evals"],
                                     {"demand": width, "full": 60, "limited": 20}[route])
                    for row in rows[1::2]:
                        self.assertEqual((row["phase"], row["appended"]), ("reread", 0))
                        self.assertEqual(row["route_evals"], width if route == "demand" else 0)
                    self.assertGreaterEqual(report["other_ns"], 0)
                    self.assertEqual(report["total_ns"], report["setup_ns"] + report["other_ns"]
                                     + sum(sum(x["ns"].values()) for x in rows))
