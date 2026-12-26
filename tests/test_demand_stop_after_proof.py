"""Synthetic fixed witness checks for early positive Horn termination."""
import json
import unittest
from unittest.mock import patch

from logistream.core.demand_core import Index
from logistream.core.semantic_core import Snapshot, verify

A = ("parent", "a", "b")
MID = ("ancestor", "a", "b")
Q = ("ancestor", "a", "c")
UNKNOWN_QUERY = ("ancestor", "c", "a")
RULES = ((Q, (A,)), (MID, (A,)), (Q, (MID,)))


class EarlyPositiveTests(unittest.TestCase):
    def test_first_proof_bytes_and_independent_check(self):
        snapshot = Snapshot(1, frozenset({A}), RULES)
        index = Index(snapshot)
        status, proof, full = index.checked(Q)
        with patch("logistream.core.demand_core.verify", wraps=verify) as checker:
            fast_status, fast_proof, fast = index.checked(Q, stop_after_proof=True)
        self.assertEqual((status, fast_status), ("PROVED", "PROVED"))
        self.assertEqual(json.dumps(proof).encode(), json.dumps(fast_proof).encode())
        checker.assert_called_once_with(snapshot, index.identity, Q, fast_proof)
        self.assertLess(fast["forward_body_visits"], full["forward_body_visits"])
        for key in ("selected_rules", "slice_body_visits", "seed_facts"):
            self.assertEqual(fast[key], full[key])

    def test_seed_nonderived_and_budget(self):
        index = Index(Snapshot(2, frozenset({A, Q}), RULES))
        status, proof, full = index.checked(Q)
        early_status, early_proof, fast = index.checked(Q, stop_after_proof=True)
        self.assertEqual((status, proof), (early_status, early_proof))
        self.assertEqual((status, proof), ("PROVED", ((Q, -1, ()),)))
        self.assertEqual(fast["forward_body_visits"], 0)
        self.assertGreater(full["forward_body_visits"], 0)

        complete = index.checked(UNKNOWN_QUERY, "all")
        early = index.checked(UNKNOWN_QUERY, "all", stop_after_proof=True)
        self.assertEqual(complete, early)
        self.assertEqual(early[:2], ("NONDERIVED", ()))
        self.assertGreater(early[2]["forward_body_visits"], 0)

        bounded = index.checked(Q, max_rules=0)
        self.assertEqual(bounded, index.checked(Q, max_rules=0, stop_after_proof=True))
        self.assertEqual(bounded[:2], ("UNKNOWN", ()))
