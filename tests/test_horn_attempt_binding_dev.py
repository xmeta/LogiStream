import unittest
from types import SimpleNamespace

from logistream.core.proof_tasks import fingerprint, oracle
from logistream.core.semantic_core import Snapshot
from reproduction.horn_attempt_binding_dev import attempt_binding
from reproduction.horn_budget_followup import adapt
from reproduction.horn_guided_original_dev import run_fixed_guidance_original
from reproduction.horn_suspension_original_dev import run_suspended_original


class HornAttemptBindingTests(unittest.TestCase):
    p = ("parent", "a", "b")
    absent = ("parent", "b", "a")
    goal = ("ancestor", "a", "b")

    def snapshots(self):
        rules = ((self.goal, (self.p,)), (self.goal, (self.absent,)))
        facts = frozenset({self.p})
        return Snapshot(0, facts, rules), Snapshot(0, facts, rules[::-1])

    def binding(self, snapshot, goal=None, **overrides):
        fields = dict(route="suspended", logical_cap=12,
                      profile_sha256="a" * 64, attempt_token="b" * 64)
        return attempt_binding(snapshot, self.goal if goal is None else goal,
                               **(fields | overrides))

    def test_same_corpus_key_different_charged_order(self):
        early, late = self.snapshots()
        self.assertEqual(fingerprint(early, self.goal), fingerprint(late, self.goal))
        self.assertTrue(oracle(early, self.goal))
        self.assertTrue(oracle(late, self.goal))
        self.assertNotEqual(early.identity, late.identity)
        a, b = (adapt(SimpleNamespace(snapshot=s, query=self.goal)) for s in (early, late))
        self.assertEqual(run_suspended_original(a, 12), ("VERIFIED", 12))
        self.assertEqual(run_suspended_original(b, 12), ("UNKNOWN", 12))
        self.assertEqual(run_suspended_original(b, 13), ("UNKNOWN", 13))
        self.assertEqual(run_suspended_original(b, 14), ("VERIFIED", 14))
        self.assertNotEqual(self.binding(early), self.binding(late))

    def test_stale_or_cross_arm_echo_does_not_equal_parent_binding(self):
        snapshot, _ = self.snapshots()
        expected = self.binding(snapshot)
        self.assertEqual(self.binding(Snapshot(0, snapshot.facts, snapshot.rules)), expected)
        cases = [self.binding(snapshot, goal=self.absent),
                 self.binding(snapshot, route="indexed"),
                 self.binding(snapshot, logical_cap=14),
                 self.binding(snapshot, profile_sha256="c" * 64),
                 self.binding(snapshot, attempt_token="d" * 64),
                 self.binding(Snapshot(1, snapshot.facts, snapshot.rules)),
                 self.binding(Snapshot(0, frozenset(), snapshot.rules))]
        self.assertTrue(all(observed != expected for observed in cases))

    def test_invalid_input_fields_are_not_coerced(self):
        snapshot, _ = self.snapshots()
        for bad in ({"route": "suspended\n"}, {"logical_cap": True},
                    {"profile_sha256": "A" * 64}, {"attempt_token": "b" * 63}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.binding(snapshot, **bad)

    def test_ordered_request_binding_does_not_bind_the_returned_score_vector(self):
        decoy = ("ancestor", "b", "a")
        rules = ((self.goal, (self.p,)), (decoy, (self.p,)))
        facts = frozenset({self.p})
        left, right = (Snapshot(0, facts, r) for r in (rules, rules[::-1]))
        cap = 38
        self.assertEqual(fingerprint(left, self.goal), fingerprint(right, self.goal))
        self.assertNotEqual(self.binding(left, route="guided", logical_cap=cap),
                            self.binding(right, route="guided", logical_cap=cap))

        # This is the trusted-table adapter, not a proposed receiver guard.
        # The hypothetical producer scores the same rule higher in either order.
        left_scores, right_scores = (1, 0), (0, 1)
        for snapshot, scores, proof in ((left, left_scores, (0,)), (right, right_scores, (1,))):
            got = run_fixed_guidance_original(snapshot, self.goal, cap, fixed_scores=scores)
            self.assertEqual((got.status, got.certificate, got.used), ("VERIFIED", proof, cap))

        # Same right request, same count and finite values, but left score positions.
        # A positive callback count shows that the misplaced vector reached search.
        misplaced = run_fixed_guidance_original(right, self.goal, cap, fixed_scores=left_scores)
        self.assertGreater(misplaced.score_calls, 0)
        self.assertEqual((misplaced.status, misplaced.certificate, misplaced.used),
                         ("UNKNOWN", None, cap))
        enough = run_fixed_guidance_original(right, self.goal, 49, fixed_scores=left_scores)
        self.assertEqual((enough.status, enough.certificate, enough.used), ("VERIFIED", (1,), 49))
