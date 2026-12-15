"""Synthetic executable checks for the separate #87 reconstruction."""
from dataclasses import replace
from datetime import date as D, datetime
import unittest

from logistream.core import gkr as g
from logistream.core import gkr_month_age as m
from logistream.core import gkr_replay as p

K0, K1, K2 = D(2026, 12, 1), D(2026, 12, 2), D(2026, 12, 3)
V19, V20, V31 = D(2026, 12, 19), D(2026, 12, 20), D(2026, 12, 31)
RULE = g.Rule("r", "*", K0, "UTC", "reported synthetic rule", "Verified",
              "age", "completed_years", 1, D.min)
OLD = g.Fact("m", "p", K0, "UTC", "coarse synthetic record", "Observed",
             "birth_month", (2000, 12), D.min)
WITHDRAW = g.Retraction("u", "p", K1, "UTC", "synthetic correction notice", "Observed", "m")
NEW = g.Fact("d", "p", K1, "UTC", "corrected synthetic record", "Observed",
             "birth_date", D(2000, 12, 20), D.min)


def store(*rows):
    result = g.Store()
    for row in rows:
        result.append(row)
    return result


def query(day=V31, known=K1, leap="feb28"):
    return g.Query("p", "age", day, known, g.Context("UTC", leap_birthday=leap))


def exception(value=99, known=K1):
    return g.RuleException("x", "p", known, "UTC", "synthetic override", "Verified",
                           "age", value, V20, D(2026, 12, 21))


def nested(value, depth):
    for _ in range(depth):
        value = (value,)
    return value


class MonthReconstructionTests(unittest.TestCase):
    def exact(self, s, snap, q, budget=100):
        item = m.bind_month_age_v1(s, snap, q, budget)
        self.assertIsNotNone(item)
        self.assertEqual(m.replay_month_age_v1(s, snap, q, budget, item), item.result)
        self.assertEqual(m.evaluate_month_age_v1(s, q, budget), item.result)
        return item

    def test_hand_calculated_six_correction_cells_in_one_current_pin(self):
        s = store(RULE, OLD, WITHDRAW, NEW)
        snap = p.pin(s)
        cells = ((V19, (25, 26), (25,)), (V20, (25, 26), (26,)), (V31, (26,), (26,)))
        for valid, early, late in cells:
            for known, value, precision, inputs in (
                (K0, early, "month", (RULE, OLD)),
                (K1, late, "day", (RULE, WITHDRAW, NEW)),
            ):
                with self.subTest(valid=valid, known=known):
                    q = query(valid, known)
                    evidence = self.exact(s, snap, q)
                    self.assertEqual(evidence.precision, precision)
                    self.assertEqual(evidence.query, q)
                    self.assertEqual(evidence.inputs, inputs)
                    self.assertEqual(evidence.result, g.Result(
                        g.VALUE, value, deps=tuple(row.rid for row in inputs),
                        rule=("r", 1), trust="Inferred"))
        self.assertEqual(tuple(s.log), (RULE, OLD, WITHDRAW, NEW))

    def test_date_api_keeps_typed_scalar_and_its_own_replay(self):
        s = store(RULE, OLD, WITHDRAW, NEW)
        snap = p.pin(s)
        before, after = query(V20, K0), query(V20, K1)
        self.assertEqual(g.evaluate(s, before).status, g.UNKNOWN)
        exact_day = p.bind(s, snap, after, 100)
        own = self.exact(s, snap, after)
        self.assertIs(type(exact_day.result.value), int)
        self.assertEqual(p.replay(s, snap, after, 100, exact_day).value, 26)
        self.assertEqual(own.result.value, (26,))
        self.assertIsNone(p.replay(s, snap, after, 100, own))
        self.assertIsNone(m.replay_month_age_v1(s, snap, after, 100, exact_day))

    def test_february_leap_policy_for_month_and_day_in_century_year(self):
        month = replace(OLD, value=(2000, 2))
        exact = replace(NEW, known_at=K0, value=D(2000, 2, 29))
        for row, policy, expected in (
            (month, "feb28", (100,)), (month, "mar1", (99, 100)),
            (exact, "feb28", (100,)), (exact, "mar1", (99,)),
        ):
            with self.subTest(attribute=row.attribute, policy=policy):
                s = store(RULE, row)
                snap = p.pin(s)
                self.assertEqual(self.exact(s, snap, query(D(2100, 2, 28), K1, policy)).result.value,
                                 expected)
                self.assertEqual(self.exact(s, snap, query(D(2100, 3, 1), K1, policy)).result.value,
                                 (100,))

    def test_entirely_and_partly_before_birth_are_not_guessed(self):
        s = store(RULE, OLD)
        snap = p.pin(s)
        for day, part in ((D(2000, 11, 30), "every"), (D(2000, 12, 2), "some")):
            with self.subTest(day=day):
                result = self.exact(s, snap, query(day, K0)).result
                self.assertEqual((result.status, result.value, result.deps), (g.UNKNOWN, None, ("r", "m")))
                self.assertIn(part, result.reason)
        self.assertEqual(self.exact(s, snap, query(D(2000, 12, 31), K0)).result.value, (0,))

    def test_matching_month_and_date_are_not_a_unique_precision(self):
        s = store(RULE, OLD, NEW)
        evidence = self.exact(s, p.pin(s), query())
        self.assertEqual((evidence.precision, evidence.result.status, evidence.result.value),
                         ("mixed", g.UNKNOWN, None))
        self.assertEqual(evidence.inputs, (RULE, OLD, NEW))

    def test_two_months_conflict_but_identical_sources_keep_both_inputs(self):
        for value, outcome in (((2000, 11), g.UNKNOWN), ((2000, 12), g.VALUE)):
            second = replace(OLD, rid="m2", evidence="another observed origin", value=value)
            s = store(RULE, OLD, second)
            evidence = self.exact(s, p.pin(s), query())
            self.assertEqual(evidence.result.status, outcome)
            self.assertEqual(evidence.inputs, (RULE, OLD, second))

    def test_exception_window_defers_month_without_changing_date_lookup(self):
        x = exception()
        s = store(RULE, OLD, WITHDRAW, NEW, x)
        snap = p.pin(s)
        active = query(V20)
        trusted = self.exact(s, snap, active)
        self.assertEqual((trusted.precision, trusted.result.status, trusted.result.value),
                         ("none", g.UNKNOWN, None))
        self.assertEqual(trusted.inputs, (RULE, x))
        self.assertEqual(g.evaluate(s, active).value, 99)
        self.assertEqual(self.exact(s, snap, query(D(2026, 12, 21))).result.value, (26,))
        self.assertEqual(self.exact(s, snap, query(V20, K0)).result.value, (25, 26))

    def test_deepest_genuine_unknown_replays_same_depth_fakes_do_not(self):
        for depth in (0, 5, 6):
            x = exception(nested(0, depth))
            s = store(RULE, OLD, x)
            snap = p.pin(s)
            q = query(V20)
            evidence = self.exact(s, snap, q)
            self.assertEqual((evidence.result.status, evidence.inputs), (g.UNKNOWN, (RULE, x)))
            changed = replace(x, value=nested(1, depth))
            self.assertIsNone(m.replay_month_age_v1(
                s, snap, q, 100, replace(evidence, inputs=(RULE, changed))))
            beyond = replace(x, value=nested(0, 7))
            self.assertIsNone(m.replay_month_age_v1(
                s, snap, q, 100, replace(evidence, inputs=(RULE, beyond))))
        too_deep = store(RULE, OLD, exception(nested(0, 7)))
        self.assertIsNone(p.pin(too_deep))
        self.assertIsNone(m.bind_month_age_v1(too_deep, None, query(V20), 100))

    def test_later_known_rule_and_exception_do_not_reach_earlier_cut(self):
        version2 = replace(RULE, rid="r2", version=2, known_at=K1)
        later = exception(known=K2)
        s = store(RULE, OLD, version2, later)
        snap = p.pin(s)
        old = self.exact(s, snap, query(V20, K0))
        revised = self.exact(s, snap, query(V20, K1))
        special = self.exact(s, snap, query(V20, K2))
        self.assertEqual((old.result.value, old.result.rule), ((25, 26), ("r", 1)))
        self.assertEqual((revised.result.value, revised.result.rule), ((25, 26), ("r2", 2)))
        self.assertEqual((special.result.status, special.inputs), (g.UNKNOWN, (version2, later)))
        for candidate, target in ((revised, old.query), (old, revised.query), (special, old.query)):
            self.assertIsNone(m.replay_month_age_v1(s, snap, target, 100, candidate))

    def test_stale_pin_and_relabelled_same_age_do_not_replace_fresh_binding(self):
        s = store(RULE, OLD)
        q = query(V31, K1)
        before = p.pin(s)
        old = self.exact(s, before, q)
        s.append(WITHDRAW)
        s.append(NEW)
        live = p.pin(s)
        self.assertIsNone(m.bind_month_age_v1(s, before, q, 100))
        self.assertIsNone(m.replay_month_age_v1(s, before, q, 100, old))
        after = self.exact(s, live, q)
        self.assertEqual(after.result.value, old.result.value)
        self.assertNotEqual((after.precision, after.inputs), (old.precision, old.inputs))
        for candidate in (old, replace(old, snapshot=live)):
            self.assertIsNone(m.replay_month_age_v1(s, live, q, 100, candidate))
        historical = self.exact(s, live, query(V31, K0))
        self.assertEqual(historical.inputs, (RULE, OLD))
        self.assertIs(historical.snapshot, live)
        self.assertIsNone(m.bind_month_age_v1(store(RULE, OLD, WITHDRAW, NEW), live, q, 100))

    def test_source_version_and_query_fields_are_checked_separately(self):
        s = store(RULE, OLD, WITHDRAW, NEW)
        snap = p.pin(s)
        q = query()
        evidence = self.exact(s, snap, q)
        for candidate in (
            replace(evidence, version="gkr-month-age/1"),
            replace(evidence, precision="month"),
            replace(evidence, result=replace(evidence.result, trust="Verified")),
            replace(evidence, inputs=(RULE, WITHDRAW, replace(NEW, evidence="different source"))),
            replace(evidence, query=replace(q, t_valid=D(2027, 1, 1))),
            replace(evidence, query=replace(q, t_known=K2)),
            replace(evidence, query=query(leap="mar1")),
        ):
            self.assertIsNone(m.replay_month_age_v1(s, snap, q, 100, candidate))
        changed = store(RULE, OLD, WITHDRAW, replace(NEW, evidence="different source"))
        other = p.pin(changed)
        replaced = self.exact(changed, other, q)
        self.assertEqual(replaced.result, evidence.result)
        self.assertNotEqual(replaced.inputs, evidence.inputs)
        self.assertIsNone(m.replay_month_age_v1(changed, other, q, 100, replace(evidence, snapshot=other)))

    def test_typed_birth_values_and_nonhistorical_observations(self):
        for row in (replace(OLD, value=(True, 12)), replace(OLD, value=(2000, 13)),
                    replace(OLD, value=(0, 12)), replace(OLD, value=[2000, 12]),
                    replace(OLD, kind="DynamicObservation"),
                    replace(NEW, value=datetime(2000, 12, 20)),
                    replace(NEW, value="2000-12-20")):
            s = store(RULE, row)
            self.assertEqual(m.evaluate_month_age_v1(s, query()).status, g.UNKNOWN)
            snap = p.pin(s)
            if snap is not None:
                self.assertEqual(self.exact(s, snap, query()).result.status, g.UNKNOWN)

    def test_trust_is_not_elevated_by_replay(self):
        for trust, status in (("Hypothesis", g.CONDITIONAL), ("Unknown", g.UNKNOWN),
                              ("Refuted", g.UNKNOWN), ("Observed", g.VALUE)):
            edited = replace(OLD, status=trust)
            s = store(RULE, edited)
            item = self.exact(s, p.pin(s), query())
            self.assertEqual(item.result.status, status)
            self.assertNotEqual(item.result.trust, "Verified")
            if trust == "Hypothesis":
                self.assertEqual((item.result.trust, item.result.assumptions),
                                 ("Hypothesis", ("hypothetical input m",)))

    def test_budget_boundary_and_same_integer_different_type(self):
        s = store(RULE, OLD)
        snap = p.pin(s)
        q = query()
        for beta in (0, 1, 32, 33):
            with self.subTest(budget=beta):
                result = self.exact(s, snap, q, beta)
                self.assertEqual(result.result.status, g.VALUE if beta >= 33 else g.UNKNOWN)
        genuine = self.exact(s, snap, q, 1)
        self.assertIsNone(m.replay_month_age_v1(s, snap, q, 1, replace(genuine, budget=True)))
        for bad in (True, False, -1, 1.0, "1"):
            self.assertIsNone(m.bind_month_age_v1(s, snap, q, bad))
            self.assertIsNone(m.replay_month_age_v1(s, snap, q, bad, genuine))
            with self.assertRaises(ValueError):
                m.evaluate_month_age_v1(s, q, bad)

    def test_unsupported_query_or_scope_defer_without_an_age(self):
        s = store(RULE, replace(OLD, tz="UTC+09:00"))
        snap = p.pin(s)
        self.assertEqual(self.exact(s, snap, query()).result.status, g.UNKNOWN)
        no_rule = store(OLD)
        self.assertEqual(self.exact(no_rule, p.pin(no_rule), query()).result.status, g.UNKNOWN)
        wrong = replace(query(), attribute="spouse")
        with self.assertRaises(ValueError):
            m.evaluate_month_age_v1(s, wrong, 100)
        self.assertIsNone(m.bind_month_age_v1(s, snap, wrong, 100))


if __name__ == "__main__":
    unittest.main()
