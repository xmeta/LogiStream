"""Synthetic #103 preflight and failure-denominator checks."""
from collections import Counter
import unittest
from unittest.mock import patch

from logistream.core.snapshot_txn import Outcome
from reproduction import amc_cycle_dev as dev


class CyclePreflightTests(unittest.TestCase):
    def test_fixed_schedule(self):
        result = dev.run()
        self.assertEqual((result["questions"], result["failures"]), (960, 0))
        self.assertFalse(result["cost_measured"])
        traces = result["traces"]
        for route, rows in traces.items():
            self.assertEqual([r["records"] for r in rows], [4, 4, 5, 7, 7])
            self.assertEqual([len(r["positives"]) for r in rows], [3, 3, 1, 3, 3])
            self.assertEqual([r["calls"]["query"] for r in rows], [64] * 5)
            self.assertEqual(rows[0]["tip"], rows[1]["tip"])
            self.assertEqual(rows[3]["tip"], rows[4]["tip"])
            self.assertEqual(rows[0]["positives"]["ancestor(a,c)"], (1, 3))
            self.assertEqual(rows[3]["positives"]["ancestor(a,d)"], (1, 6))
            self.assertNotIn("ancestor(a,d)", rows[2]["positives"])
            self.assertNotIn("ancestor(a,c)", rows[3]["positives"])
        self.assertEqual(len({r["snapshot"] for r in traces["periodic_snapshot"]}), 5)
        self.assertEqual([r["calls"]["replay"] for r in traces["no_consolidation"]], [1] * 5)
        self.assertEqual([r["calls"]["replay"] for r in traces["replay_per_query"]], [64] * 5)

    def test_unavailable_cycle_and_inconclusive_query_stay_in_denominator(self):
        stage, online = dev.SnapshotStore.stage, dev._online

        def limited(store, job, tip):
            return Outcome("UNKNOWN", "budget exhausted") if job == "dev-3" else stage(store, job, tip)

        def inconclusive(view, text):
            if len(view[1]) == 5 and text == "ancestor(a,b)":
                raise ValueError("inconclusive")
            return online(view, text)

        with patch.object(dev.SnapshotStore, "stage", limited), patch.object(dev, "_online", inconclusive):
            result = dev.run()
        self.assertEqual((result["questions"], result["failures"]), (960, 66))
        for route, rows in result["traces"].items():
            self.assertEqual(rows[2]["abstained"], 64 if route == "periodic_snapshot" else 1)
            self.assertFalse(rows[3]["failures"])

    def test_outer_cap(self):
        counts = Counter()
        dev.charge(counts, "ingest")
        with self.assertRaises(ValueError):
            dev.charge(counts, "ingest")
        self.assertEqual(counts, {"ingest": 1})
