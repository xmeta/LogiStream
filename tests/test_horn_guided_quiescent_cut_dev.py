import random
import unittest
from unittest.mock import patch

from logistream.core.proof_tasks import oracle
from logistream.core.semantic_core import Snapshot
from reproduction import horn_guided_original_dev as dev
from reproduction.horn_original_check import check_original, check_original_symbolic_cut


class GuidedQuiescentCutDevelopmentTests(unittest.TestCase):
    a = ("ancestor", "a", "c")
    b = ("ancestor", "b", "c")
    p = ("parent", "b", "c")
    rules = ((a, (b,)), (b, (a,)), (b, (p,)))

    def run_cut(self, snap, cap):
        return dev.run_fixed_guidance_original(snap, self.a, cap,
                                              fixed_scores=(0,) * len(snap.rules),
                                              verify_negative=True)

    def test_missing_support_cut_and_actual_positive_witness(self):
        missing = Snapshot(0, frozenset(), self.rules)
        with patch.object(dev, "check_original_symbolic_cut",
                          wraps=check_original_symbolic_cut) as checker:
            got = self.run_cut(missing, 500)
            self.assertEqual((got.status, got.certificate),
                             ("NONDERIVED", frozenset({self.a, self.b, self.p})))
            checker.assert_called_once()
            original, cut, remaining = checker.call_args.args
            self.assertIs(original.rules, missing.rules)
            self.assertIs(original.facts, missing.facts)
            self.assertEqual(remaining, 500 - (got.used - got.check))
            self.assertEqual(check_original(original, False, cut, 100)[0], "INVALID")
            self.assertEqual(check_original_symbolic_cut(original, {self.a, self.b}, 100)[0],
                             "INVALID")
        found = self.run_cut(Snapshot(1, frozenset({self.p}), self.rules), 500)
        self.assertEqual((found.status, found.certificate, found.cut), ("VERIFIED", (2, 0), 0))

    def test_budget_meters_cut_materialization_and_original_check(self):
        extra = tuple((("ancestor", "d", f"e{i}"), (("parent", "d", f"e{i}"),))
                      for i in range(8))
        snap = Snapshot(0, frozenset(), self.rules)
        frozen = self.run_cut(snap, 500)
        extended = self.run_cut(Snapshot(0, frozenset(), self.rules + extra), 500)
        self.assertEqual(frozen.certificate, extended.certificate)
        self.assertEqual(extended.cut - frozen.cut, 8)
        self.assertEqual(extended.check - frozen.check, 8)
        self.assertEqual(self.run_cut(snap, frozen.used), frozen)
        stops = set()
        for cap in range(frozen.used):
            short = self.run_cut(snap, cap)
            self.assertEqual((short.status, short.certificate, short.used), ("UNKNOWN", None, cap))
            stops.add(short.stop)
        self.assertTrue({"cut", "materialize", "check"} <= stops)

    def test_false_quiescence_or_omitted_producer_cannot_certify(self):
        input_snapshot = Snapshot(0, frozenset({self.p}), ((self.a, (self.p,)),))

        def false_idle(snap, goal, scorer, **kwargs):
            return kwargs["on_quiescence"](snap, goal, {self.p})

        with patch.object(dev, "_search", false_idle):
            got = self.run_cut(input_snapshot, 100)
        self.assertEqual((got.status, got.stop, got.certificate),
                         ("UNKNOWN", "incomplete agenda", None))
        # Model a faulty extractor claiming no producer. The independent
        # verifier checks the actual original producer, not the search view.
        with patch.object(dev, "_cut_at_quiescence", return_value=dev._RawCut({self.a})):
            with patch.object(dev, "_search", false_idle):
                got = self.run_cut(input_snapshot, 100)
        self.assertEqual((got.status, got.stop, got.certificate), ("INVALID", "check", None))

    def test_differential_on_public_synthetic_facts_and_rules(self):
        rng = random.Random(69)
        atoms = (self.a, self.b, self.p, ("parent", "d", "e"))
        for i in range(240):
            rules = tuple((rng.choice(atoms), tuple(rng.choices(atoms, k=rng.randrange(1, 4))))
                          for _ in range(rng.randrange(10)))
            snapshot = Snapshot(i, frozenset(a for a in atoms if rng.randrange(3) == 0), rules)
            out = self.run_cut(snapshot, 5000)
            self.assertEqual(out.status, "VERIFIED" if oracle(snapshot, self.a) else "NONDERIVED")
