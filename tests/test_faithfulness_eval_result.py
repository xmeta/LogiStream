"""The archived #77 evaluation result matches its protocol files and a live recomputation."""
from hashlib import sha256
import json
from pathlib import Path
import unittest

from reproduction.faithfulness_eval import _report

ROOT = Path(__file__).resolve().parents[1]


class FaithfulnessEvalResult(unittest.TestCase):
    def test_archive(self):
        archive = json.loads((ROOT / "results/faithfulness-eval-v1.json").read_text())
        self.assertEqual(archive["commit"], "75aa95693c04c05ed5e9e0559dfdcd17036ea4eb")
        self.assertEqual(archive["status"], "SUPPORTED")
        self.assertEqual(archive["positive_control_detected"], 24)
        self.assertEqual((archive["injections"], archive["refuted_premise_checks"]), (432, 72))
        counts = archive["systems"]["frontend"]["all"]["counts"]
        self.assertEqual({k: v for k, v in counts.items() if v},
                         {"faithful_accept": 72, "faithful_nonderived": 72,
                          "faithful_abstain": 240, "unfaithful_abstain": 96})
        for name in ("reproduction/faithfulness_panel.py", "reproduction/faithfulness_eval.py",
                     "docs/faithfulness-eval-protocol.md"):
            self.assertEqual(archive["sha256"][name], sha256((ROOT / name).read_bytes()).hexdigest())
        # Deterministic replay of the archived run.
        live = json.loads(json.dumps(_report("test"), ensure_ascii=False))
        for key in ("status", "criteria", "systems", "rows", "injection_rows", "premise_rows"):
            self.assertEqual(live[key], archive[key], key)


if __name__ == "__main__":
    unittest.main()
