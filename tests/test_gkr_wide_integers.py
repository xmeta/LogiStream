"""Wide integers at the public #86 evaluate and local replay boundaries."""
from datetime import date
import sys
import unittest

from logistream.core import gkr as g
from logistream.core import gkr_replay as replay

D0, D1, D2 = (date(2026, 12, d) for d in (14, 15, 16))
QUERY = g.Query("a", "x", D1, D2, g.Context("UTC"))
HUGE = 1 << 15000


def fact(rid, value, known=D0, status="Observed"):
    return g.Fact(rid, "a", known, "UTC", "origin:" + rid, status,
                  "x", value, D0)


def rule(rid, version):
    return g.Rule(rid, "*", D0, "UTC", "origin:" + rid, "Verified",
                  "x", "completed_years", version, D0)


def override(value):
    return g.RuleException("e", "a", D0, "UTC", "origin:e", "Observed",
                           "x", value, D0, D2)


def source(*rows):
    store = g.Store()
    for row in rows:
        store.append(row)
    return store


class WideIntegerTests(unittest.TestCase):
    def checked(self, store, *, query=QUERY, budget=100):
        result = g.evaluate(store, query, budget)
        snapshot = replay.pin(store)
        self.assertIsNotNone(snapshot)
        receipt = replay.bind(store, snapshot, query, budget)
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt.result, result)
        self.assertEqual(replay.replay(store, snapshot, query, budget, receipt), result)
        return result, receipt.inputs

    def test_equal_single_and_nested_values_keep_provenance(self):
        for number in (10**4299, 10**4300, HUGE, -HUGE):
            for value in (number, (False, (number, "a", None, D0))):
                with self.subTest(bits=number.bit_length(), negative=number < 0,
                                  nested=type(value) is tuple):
                    single = self.checked(source(fact("a", value)))[0]
                    self.assertEqual((single.status, single.deps), (g.VALUE, ("a",)))
                    self.assertTrue(single.value == value)
                    both, inputs = self.checked(source(
                        fact("a", value), fact("b", value, D2, "Hypothesis")))
                    self.assertEqual((both.status, both.trust, both.deps),
                                     (g.CONDITIONAL, "Hypothesis", ("a", "b")))
                    self.assertTrue(both.value == value)
                    self.assertEqual(inputs, (("a", "origin:a", "Observed"),
                                              ("b", "origin:b", "Hypothesis")))

    def test_distinct_values_and_tagged_values_do_not_merge(self):
        for left, right in ((HUGE, HUGE+1), (-HUGE, HUGE), (True, 1), (False, 0),
                            ((HUGE, (True,)), (HUGE, (1,))),
                            ((-HUGE, "x"), (-HUGE, "y"))):
            outcome, inputs = self.checked(source(fact("b", left), fact("a", right)))
            self.assertEqual((outcome.status, outcome.reason, outcome.deps, inputs),
                             (g.UNKNOWN, "conflicting x: a, b", (), ()))

    def test_missing_budget_and_knowledge_date_are_distinct(self):
        s = source(fact("a", HUGE), fact("b", HUGE+1, D2))
        old = g.Query("a", "x", D1, D1, g.Context("UTC"))
        self.assertTrue(self.checked(s, query=old)[0].value == HUGE)
        self.assertEqual(self.checked(s, budget=1)[0].reason, "budget exhausted")
        self.assertIn("no x known", self.checked(source())[0].reason)

    def test_duplicate_version_diagnostic_and_numeric_order(self):
        for top, reason in ((1, "ambiguous rule version 1"),
                            (10**639, "ambiguous rule version " + "1" + "0"*639),
                            (10**640, "ambiguous large rule version: r, s"),
                            (HUGE, "ambiguous large rule version: r, s")):
            out, _ = self.checked(source(rule("s", top), rule("r", top), override(42)))
            self.assertEqual((out.status, out.reason, out.rule), (g.UNKNOWN, reason, ()))
        out, inputs = self.checked(source(rule("r", HUGE), rule("s", HUGE+1), override(HUGE)))
        self.assertEqual((out.status, out.trust, out.deps), (g.VALUE, "Inferred", ("s", "e")))
        self.assertTrue(out.rule == ("s", HUGE+1) and out.value == HUGE)
        self.assertEqual(inputs, (("s", "origin:s", "Verified"), ("e", "origin:e", "Observed")))

    def test_existing_fallback_values_are_not_broadened_to_replay(self):
        s = source(fact("a", 1.0), fact("b", 1.0))
        self.assertEqual(g.evaluate(s, QUERY).status, g.VALUE)
        self.assertIsNone(replay.pin(s))
        self.assertEqual(g.evaluate(source(fact("a", 1.0), fact("b", 1)), QUERY).status, g.UNKNOWN)
        mixed = source(fact("a", (HUGE, 1.0)), fact("b", (HUGE, 1.0)))
        out = g.evaluate(mixed, QUERY)
        limit = sys.get_int_max_str_digits()
        if 0 < limit < 4516:  # (1 << 15000) has 4516 decimal digits.
            self.assertEqual((out.status, out.reason), (g.UNKNOWN, "cannot compare fact values for x"))
        else:
            self.assertEqual(out.status, g.VALUE)
            self.assertTrue(out.value == (HUGE, 1.0))

    def test_fallback_does_not_call_type_equality(self):
        class NoEquality(type):
            def __eq__(self, other):
                raise AssertionError("type equality must not be invoked")

        class LocalValue(metaclass=NoEquality):
            __hash__ = None

            def __repr__(self):
                return "local-value"

        value = LocalValue()
        out = g.evaluate(source(fact("a", value), fact("b", LocalValue())), QUERY)
        self.assertEqual((out.status, out.deps), (g.VALUE, ("a", "b")))
        self.assertIs(out.value, value)
