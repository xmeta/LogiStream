"""Fixed synthetic checks for the #88 local identity boundary."""
from dataclasses import replace
from datetime import date
import sys
import unittest
from unittest.mock import patch

from logistream.core import gkr, gkr_replay
from reproduction import gkr_age_evaluator_binding_dev as dev

BIRTH = date(2000, 2, 29)
KNOWN = date(2021, 1, 1)
USUAL = date(2026, 12, 20)
EDGE = date(2026, 2, 28)
RULE = gkr.Rule("r", "*", BIRTH, "UTC", "rule-spec", "Verified",
                "age", "completed_years", 1, BIRTH)
FACT = gkr.Fact("b", "p", KNOWN, "UTC", "birth-source", "Observed",
                "birth_date", BIRTH, BIRTH)


def make(*rows):
    s = gkr.Store()
    for row in rows:
        s.append(row)
    return s


def ask(d=USUAL, policy="feb28", known=KNOWN):
    return gkr.Query("p", "age", d, known, gkr.Context("UTC", leap_birthday=policy))


class EvaluatorBindingTests(unittest.TestCase):
    def host(self, s, q=None, budget=10, version=1):
        return dev.FixedAgeHost(s, q or ask(), budget, "r", version)

    CASES = (
        (USUAL, "feb28", 26), (USUAL, "mar1", 26),
        (EDGE, "feb28", 26), (EDGE, "mar1", 25),
        (date(2024, 2, 28), "feb28", 23), (date(2024, 2, 29), "mar1", 24),
    )

    def test_finite_calendar_oracle_without_hook(self):
        s = make(RULE, FACT)
        for d, policy, val in self.CASES:
            host = self.host(s, ask(d, policy))
            receipt = host.offer()
            self.assertIsNotNone(receipt)
            result = host.check(receipt)
            self.assertIsNotNone(result)
            self.assertEqual((result.value, result.trust, result.deps),
                             (val, "Inferred", ("r", "b")))

    def _with_call_observation(self, call, targets):
        # Never replace any existing hook, even one we could restore.
        if sys.getprofile() is not None:
            self.skipTest("actual call trace not verified: existing profile hook left untouched")
        seen = []

        def observe(frame, event, _arg):
            if event == "call":
                for code in targets:
                    if frame.f_code is code:
                        seen.append(code)

        sys.setprofile(observe)
        try:
            result = call()
        finally:
            sys.setprofile(None)
        self.assertIsNone(sys.getprofile())
        self.assertEqual(seen, list(targets))
        return result

    def test_actual_call_chain_without_timing(self):
        targets = tuple(f.__code__ for f in (
            gkr_replay.bind, gkr.evaluate, gkr._age, gkr.completed_years, gkr._leap))
        s = make(RULE, FACT)
        for d, policy, _ in self.CASES:
            owner = self.host(s, ask(d, policy))
            receipt = self._with_call_observation(owner.offer, targets)
            self.assertIsNotNone(receipt)
            result = self._with_call_observation(lambda: owner.check(receipt), targets)
            self.assertIsNotNone(result)

    def test_missing_or_reconfiguring_route_abstains(self):
        s = make(RULE, FACT)
        q = ask()
        owner = self.host(s, q)
        receipt = owner.offer()
        for module, name in (
            (gkr, "RULES"), (gkr, "Store"), (gkr, "Budget"), (gkr, "_leap"),
            (gkr, "evaluate"), (gkr_replay, "bind"), (gkr_replay, "replay"),
        ):
            previous = getattr(module, name)
            try:
                delattr(module, name)
                self.assertIsNone(owner.offer())
                self.assertIsNone(owner.check(receipt))
                self.assertIsNone(self.host(s, q).offer())
                setattr(module, name, None)
                self.assertIsNone(owner.check(receipt))
            finally:
                setattr(module, name, previous)
            self.assertIsNotNone(owner.check(receipt))
        with patch.dict(gkr.RULES):
            del gkr.RULES["completed_years"]
            self.assertIsNone(owner.check(receipt))
        self.assertIsNotNone(owner.check(receipt))

    def test_equal_value_replacements_do_not_use_a_receipt(self):
        s = make(RULE, FACT)
        q, edge = ask(), ask(EDGE)
        owner = self.host(s, q)
        receipt = owner.offer()
        old = gkr_replay.bind(s, gkr_replay.pin(s), q, 10)
        proper = gkr.completed_years
        fallback = lambda b, d, _: proper(b, d, "mar1")
        original_dispatch = gkr.RULES["completed_years"]
        with patch.dict(gkr.RULES, {"completed_years": lambda env: original_dispatch(env)}):
            self.assertEqual(gkr.evaluate(s, q), old.result)
            self.assertIsNone(owner.offer())
            self.assertIsNone(owner.check(receipt))
        with patch.object(gkr, "RULES", dict(gkr.RULES)):
            self.assertEqual(gkr.evaluate(s, q), old.result)
            self.assertIsNone(owner.check(receipt))
        with patch.object(gkr, "completed_years", fallback):
            self.assertEqual(gkr.evaluate(s, q), old.result)
            self.assertEqual(gkr.evaluate(s, edge).value, 25)
            self.assertIsNone(owner.check(receipt))
        with patch.object(gkr, "_leap", lambda _: False):
            self.assertEqual(gkr.evaluate(s, q), old.result)
            self.assertIsNone(owner.check(receipt))
        with patch.object(gkr_replay, "evaluate", lambda *_: old.result):
            self.assertIsNone(owner.check(receipt))
        original_code = gkr._leap.__code__
        try:
            gkr._leap.__code__ = (lambda _y: False).__code__
            self.assertIsNone(owner.check(receipt))
        finally:
            gkr._leap.__code__ = original_code
        self.assertIsNotNone(owner.check(receipt))

    def test_rule_input_policy_receipts_and_abstention(self):
        s = make(RULE, FACT)
        host = self.host(s)
        old = host.offer()
        # Same result at this date is not a reason to accept an old receipt.
        for next_host in (
            self.host(s, ask(policy="mar1")),
            self.host(make(replace(RULE, version=2), FACT), version=2),
            self.host(make(RULE, replace(FACT, evidence="new-source"))),
        ):
            new = next_host.offer()
            self.assertEqual(new.bound.result.value, old.bound.result.value)
            self.assertIsNone(next_host.check(old))
            self.assertIsNone(next_host.check(replace(old, owner=new.owner)))
            grafted = replace(old.bound, snapshot=new.bound.snapshot, query=new.bound.query)
            self.assertIsNone(next_host.check(replace(old, owner=new.owner, bound=grafted)))
        self.assertIsNone(host.check(replace(old)))
        self.assertIsNone(self.host(make(RULE, FACT), version=2).offer())
        self.assertIsNone(self.host(make(RULE, FACT), ask(EDGE, known=BIRTH)).offer())
        self.assertIsNone(self.host(make(RULE, FACT), budget=1).offer())
        self.assertIsNone(self.host(make(RULE, replace(FACT, status="Hypothesis"))).offer())
        exception = gkr.RuleException("e", "p", KNOWN, "UTC", "hold", "Observed",
                                      "age", 26, EDGE, date(2026, 12, 31))
        self.assertEqual(gkr.evaluate(make(RULE, FACT, exception), ask()).value, 26)
        self.assertIsNone(self.host(make(RULE, FACT, exception)).offer())
        s.append(exception)
        self.assertIsNone(host.check(old))
