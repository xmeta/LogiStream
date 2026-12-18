import unittest

from reproduction import received_horn_evidence_dev as dev
from reproduction.horn_budget_solver import Query
from reproduction.horn_original_check import check_original


class ReceivedEvidenceTests(unittest.TestCase):
    def test_missing_evidence_is_unknown(self):
        self.assertEqual(dev.receive(dev.Card(dev.VERSION, dev.CLAIM, None)), ("UNKNOWN", 0))

    def test_target_evidence_is_verified(self):
        self.assertEqual(dev.receive(dev.Card(dev.VERSION, dev.CLAIM, "target")), ("VERIFIED", 5))

    def test_existing_proof_for_other_goal_is_not_a_target_proof(self):
        self.assertEqual(check_original(Query(dev.FACTS, dev.RULES, 2), True, (0,), 5),
                         ("VERIFIED", 3))
        card = dev.Card(dev.VERSION, dev.CLAIM, "different-goal")
        self.assertEqual(dev.receive(card), ("INVALID", 3))
