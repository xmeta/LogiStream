import unittest
from unittest.mock import patch

from reproduction import gkr_comparison_preflight_dev as pre


class ComparisonPreflight(unittest.TestCase):
    def test_lanes_match_but_admission_is_not_granted(self):
        report = pre.inspect()
        self.assertEqual(set(report["lanes"]), {"direct", "full", "limited", "lazy"})
        for lane in report["lanes"].values():
            self.assertEqual(lane, {
                "requests": 20, "operations": 25, "full_answers_match": True,
            })
        self.assertEqual(len(report["source_sha256"]), 6)
        self.assertTrue(all(len(digest) == 64 for digest in report["source_sha256"].values()))
        phase = {row["phase"]: row["status"] for row in report["phases"]}
        self.assertEqual(phase["historical_reads"], "PARTIAL")
        self.assertEqual(phase["evict_and_reread"], "MISSING")
        self.assertEqual(report["benchmark"]["admission"], "NO_GO")
        self.assertFalse(report["benchmark"]["equal_resource_budget_established"])
        self.assertIsNone(report["benchmark"]["timing"])
        self.assertIsNone(report["benchmark"]["peak_rss"])
        self.assertEqual(report["benchmark"]["evaluation_rows"], 0)

    def test_changed_provenance_or_attempt_identity_fails_closed(self):
        run = pre.attempts.run

        def corrupt_answer(route):
            data = run(route)
            if route == "lazy":
                read = next(row for row in data["committed"] if row["kind"] == "read")
                read["detail"]["answer"]["sources"] = ("wrong-source",)
            return data

        with patch.object(pre.attempts, "run", side_effect=corrupt_answer):
            with self.assertRaisesRegex(ValueError, "full recomputation"):
                pre.inspect()

        def corrupt_attempt(route):
            data = run(route)
            if route == "limited":
                data["attempts"][0]["attempt"] = 2
            return data

        with patch.object(pre.attempts, "run", side_effect=corrupt_attempt):
            with self.assertRaisesRegex(ValueError, "attempt accounting"):
                pre.inspect()
