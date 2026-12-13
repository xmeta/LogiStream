"""Replay deterministic #69 results in existing Reference CI test discovery."""
import json
from pathlib import Path
import unittest

from reproduction.horn_budget_followup import compare as compare_cycle
from reproduction.horn_cut_witness import compare as compare_witness

RESULTS = Path(__file__).resolve().parents[1] / "results"


class HornDeterministicReplayTests(unittest.TestCase):
    def assert_replay(self, filename, compare):
        observed = json.dumps(compare(), sort_keys=True, indent=2) + "\n"
        # Read in text mode so checkout newline conversion is not a mismatch.
        self.assertEqual(observed, (RESULTS / filename).read_text(encoding="utf-8"))

    def test_cycle_fallback_reproduces_archived_outcomes(self):
        self.assert_replay("horn-budget-h-followup.json", compare_cycle)

    def test_cut_witness_reproduces_archived_outcomes(self):
        self.assert_replay("horn-cut-witness.json", compare_witness)


if __name__ == "__main__":
    unittest.main()
