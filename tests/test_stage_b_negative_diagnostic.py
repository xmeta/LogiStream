import json
from pathlib import Path
import tempfile
import unittest

from logistream.core.semantic_core import Snapshot
from reproduction.stage_b_negative_diagnostic import audit, negative_case, read_h_slice

ROOT = Path(__file__).resolve().parents[1]


class NegativeDiagnosticTest(unittest.TestCase):
    def test_irrelevant_chain_and_budget_boundary(self):
        a, b, c, q = (("parent", x, "z") for x in "abcq")
        snap = Snapshot(0, frozenset({a}), ((b, (a,)), (c, (b,))))
        record = negative_case(snap, q, 1)
        self.assertEqual(record["bounded_status"], "UNKNOWN")
        self.assertEqual(record["full_firings"], 2)
        self.assertEqual(record["demand_rules"], 0)
        self.assertEqual(record["demand_firings"], 0)
        self.assertEqual(negative_case(snap, q, 2)["bounded_status"], "NONDERIVED")
        with self.assertRaisesRegex(ValueError, "not a negative"):
            negative_case(snap, c, 2)

    def test_wrong_archive_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "archive.gz"
            path.write_bytes(b"wrong archive")
            with self.assertRaisesRegex(ValueError, "unexpected archive blob"):
                read_h_slice(path)

    def test_archived_diagnostic_replays(self):
        actual = audit(ROOT / "results/stage-b/test-rows.jsonl.gz")
        expected = json.loads((ROOT / "results/stage-b-negative-diagnostic.json").read_text())
        self.assertEqual(actual, expected)
        self.assertEqual(actual["negatives_checked"], 259)
        self.assertEqual(actual["archived_unknown_negatives"], 242)
        self.assertEqual(actual["unresolved_summary"]["full_firings"]["median"], 66)
        self.assertEqual(actual["unresolved_summary"]["demand_firings"]["median"], 10)


if __name__ == "__main__":
    unittest.main()
