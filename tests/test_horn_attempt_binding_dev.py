import unittest
from types import SimpleNamespace

from logistream.core.proof_tasks import fingerprint, oracle
from logistream.core.semantic_core import Snapshot
from reproduction.horn_attempt_binding_dev import attempt_binding
from reproduction.horn_budget_followup import adapt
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
