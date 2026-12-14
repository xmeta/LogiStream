import unittest
from unittest.mock import patch

from logistream.core.guided_search import Result, search
from logistream.core.semantic_core import Snapshot
from reproduction import horn_guided_original_dev as dev
from reproduction.horn_original_check import check_original


class FixedGuidedOriginalTests(unittest.TestCase):
    fact = ("parent", "a", "b")
    middle = ("ancestor", "a", "b")
    goal = ("ancestor", "a", "c")
    rules = ((goal, (fact,)), (middle, (fact,)), (goal, (middle,)))

    def test_real_candidate_order_changes_derivation(self):
        snap = Snapshot(0, frozenset({self.fact}), self.rules)
        for scores, cert in (((3, 2, 0), (0,)), ((0, 2, 3), (1, 2))):
            with self.subTest(scores=scores), patch.object(
                dev, "check_original", wraps=check_original,
            ) as check:
                legacy = search(snap, self.goal, lambda _, ids: [scores[i] for i in ids], budget=10)
                self.assertEqual(legacy.status, "VERIFIED")
                self.assertEqual(tuple(i for _, i, _ in legacy.proof if i != -1), cert)
                observed = dev.run_fixed_guidance_original(snap, self.goal, 1000,
                                                           fixed_scores=scores)
                self.assertEqual((observed.status, observed.certificate), ("VERIFIED", cert))
                check.assert_called_once()
                original, sign, proof, remaining = check.call_args.args
                self.assertIs(original.rules, snap.rules)
                self.assertIs(original.facts, snap.facts)
                self.assertIs(sign, True)
                self.assertEqual(proof, cert)
                self.assertEqual(remaining, 1000 - (observed.used - observed.check))

    def test_budget_spans_scoring_materialization_and_verification(self):
        snap = Snapshot(0, frozenset({self.fact}), self.rules)
        run = lambda cap: dev.run_fixed_guidance_original(snap, self.goal, cap,
                                                         fixed_scores=(0, 2, 3))
        enough = run(1000)
        self.assertEqual(run(enough.used), enough)
        self.assertEqual((run(enough.used - 1).status, run(enough.used - 1).stop),
                         ("UNKNOWN", "check"))
        for cap in range(enough.used):
            stop = run(cap)
            self.assertEqual((stop.status, stop.certificate, stop.used), ("UNKNOWN", None, cap))
        self.assertTrue({"index", "search", "score", "materialize", "check"} <=
                        {run(cap).stop for cap in range(enough.used)})

    def test_empty_proof_is_not_negative_evidence(self):
        snap = Snapshot(0, frozenset(), self.rules)
        self.assertEqual(search(snap, self.goal, budget=100).status, "NONDERIVED")
        with patch.object(dev, "check_original", wraps=check_original) as check:
            result = dev.run_fixed_guidance_original(snap, self.goal, 100, fixed_scores=(0, 2, 3))
            self.assertEqual((result.status, result.stop, result.certificate, result.check),
                             ("UNKNOWN", "missing negative evidence", None, 0))
            check.assert_not_called()

    def test_invalid_raw_candidate_is_not_exported(self):
        snap = Snapshot(0, frozenset({self.fact}), self.rules)
        ungrounded = Result("CANDIDATE", ((self.goal, 2, ()),), 1, 1, 0)
        with patch.object(dev, "_search", return_value=ungrounded):
            result = dev.run_fixed_guidance_original(snap, self.goal, 100, fixed_scores=(0, 2, 3))
            self.assertEqual((result.status, result.stop, result.certificate),
                             ("INVALID", "check", None))
