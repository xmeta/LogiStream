"""Dev-only counterexample to interpreting contract success as broad coverage."""
import unittest
from unittest.mock import patch

from logistream.core.faithfulness import SemanticRecord, UNSUPPORTED
from reproduction import faithfulness_eval as evaluation


class FaithfulnessScope(unittest.TestCase):
    def test_contract_can_pass_with_only_json_enabled(self):
        original = evaluation.semantic

        def json_only(system, row, persons):
            record = original(system, row, persons)
            if system == "frontend" and row["language"] != "json":
                return SemanticRecord(record.provenance, UNSUPPORTED, ())
            return record

        baseline = evaluation.report("dev")
        with patch.object(evaluation, "semantic", json_only):
            restricted = evaluation.report("dev")

        for result, covered in ((baseline, 72), (restricted, 12)):
            metrics = result["systems"]["frontend"]["all"]
            self.assertEqual(result["status"], "SUPPORTED")
            self.assertEqual(metrics["unfaithful_accept"][:2], [0, 240])
            self.assertEqual(metrics["coverage"][:2], [covered, 120])
            self.assertEqual(result["positive_control_detected"], 12)
            self.assertEqual(result["injections"], 6 * metrics["counts"]["faithful_accept"])
