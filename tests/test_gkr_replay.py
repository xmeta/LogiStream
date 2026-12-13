import unittest
from dataclasses import replace
from datetime import date, datetime, timezone

from logistream.core.gkr import Context, Fact, Retraction, Rule, Store, evaluate
from logistream.core.gkr_clock import query_at_utc_v1
from logistream.core.gkr_replay import bind, pin, replay


D = date(2024, 3, 1)
NEXT = date(2024, 3, 2)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.s = Store()
        self.rule = Rule("v1", "*", D, "UTC", "spec", "Verified",
                         "age", "completed_years", 1, D)
        self.fact = Fact("b", "p", D, "UTC", "birth", "Observed",
                         "birth_date", date(2023, 3, 1), D)
        self.s.append(self.rule)
        self.s.append(self.fact)
        self.q = query_at_utc_v1("p", "age", valid_utc=datetime(2024, 3, 1, tzinfo=timezone.utc),
                                 known_through=D, context=Context("UTC"))
        self.snap = pin(self.s)
        self.b = bind(self.s, self.snap, self.q, 50)

    def test_independent_inputs(self):
        q = self.q
        self.assertEqual(self.b.inputs, (("v1", "spec", "Verified"), ("b", "birth", "Observed")))
        self.assertEqual(replay(self.s, self.snap, q, 50, self.b), evaluate(self.s, q))
        for change in (dict(entity="q"), dict(attribute="birth_date"), dict(t_valid=NEXT),
                       dict(t_known=NEXT), dict(context=Context("UTC", leap_birthday="mar1")),
                       dict(context=Context("UTC+01:00"))):
            self.assertIsNone(replay(self.s, self.snap, replace(q, **change), 50, self.b))
        for budget in (49, True, -1):
            self.assertIsNone(replay(self.s, self.snap, q, budget, self.b))
        self.assertIsNone(replay(self.s, pin(self.s), q, 50, self.b))
        self.assertEqual(self.s.log, [self.rule, self.fact])

    def test_modified_output(self):
        b = self.b
        self.assertEqual(b.result.value, 1)
        for change in (dict(value=True), dict(value=2), dict(rule=("v1", True)),
                       dict(trust="Verified"), dict(deps=()), dict(status="UNKNOWN")):
            self.assertIsNone(replay(self.s, self.snap, self.q, 50,
                                     replace(b, result=replace(b.result, **change))))
        for candidate in (replace(b, inputs=()), replace(b, version="other"), {}):
            self.assertIsNone(replay(self.s, self.snap, self.q, 50, candidate))

    def test_same_value_rule_change_and_retraction(self):
        self.s.append(replace(self.rule, rid="v2", version=2, known_at=NEXT))
        self.assertIsNone(replay(self.s, self.snap, self.q, 50, self.b))
        snap = pin(self.s)
        q = replace(self.q, t_known=NEXT)
        self.assertEqual(bind(self.s, snap, self.q, 50).result, self.b.result)
        b = bind(self.s, snap, q, 50)
        self.assertEqual((b.result.value, b.result.rule), (1, ("v2", 2)))
        self.s.append(Retraction("r", "p", NEXT, "UTC", "withdraw", "Observed", "b"))
        self.assertIsNone(replay(self.s, snap, q, 50, b))
        new = bind(self.s, pin(self.s), q, 50)
        self.assertEqual((new.result.status, new.result.deps), ("UNKNOWN", ("v2", "r")))

    def test_deferral_and_unsupported(self):
        b = bind(self.s, self.snap, self.q, 0)
        self.assertEqual(replay(self.s, self.snap, self.q, 0, b).status, "UNKNOWN")
        other = Store()
        for row in self.s.log:
            other.append(row)
        self.assertIsNone(bind(other, self.snap, self.q, 50))
        other.append(replace(self.fact, rid="mutable", value=[]))
        self.assertIsNone(pin(other))
        self.s.log.pop()
        self.assertIsNone(pin(self.s))
        self.assertIsNone(bind(self.s, self.snap, self.q, 50))
