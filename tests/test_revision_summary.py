"""Synthetic fixed-panel coverage for the revision summary."""
from contextlib import redirect_stdout
from io import StringIO
from itertools import product
import unittest

from reproduction.revision_forest import ORDERS
from reproduction.revision_summary import summarize


def panel():
    rows = []
    times = {"fresh": 4_000_000, "flush": 2_000_000, "retain": 1_000_000}
    for length, count, fixed in product((256, 2048), (1, 16), (True, False)):
        for seed, order in enumerate(ORDERS, 101):
            runs = {route: dict(ns=times[route], p95_ns=1000, peak=1024,
                                builds=length * count, history_bytes=512)
                    for route in order}
            rows.append(dict(length=length, count=count, fixed=fixed, seed=seed,
                             runs=runs, labels={"fixture": length * count}))
    return rows


class RevisionSummaryTests(unittest.TestCase):
    def test_positive_integer_totals_keep_all_cells_and_denominators(self):
        rows = panel()
        with redirect_stdout(StringIO()) as output:
            summarize(rows)
        *cells, totals = output.getvalue().splitlines()
        self.assertEqual(len(cells), 8)
        self.assertTrue(all(line.split()[3:6] == ["4.00/2.00/1.00", "0.5", "6"] for line in cells))
        self.assertEqual(totals, "Counter({'fixture': 470016}) 470016 55248")

    def test_invalid_total_time_fails_before_aggregation(self):
        for route in ("fresh", "flush", "retain"):
            for value in (0, -1, True, 1.0, "1"):
                rows = panel()
                rows[0]["runs"][route]["ns"] = value
                with self.subTest(route=route, value=value), redirect_stdout(StringIO()) as output:
                    with self.assertRaisesRegex(ValueError, "^incomplete or inconsistent run$"):
                        summarize(rows)
                self.assertEqual(output.getvalue(), "")
