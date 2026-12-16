import unittest
from dataclasses import replace
from datetime import date as D

from logistream.core import gkr as g
from logistream.core import gkr_month_age as m
from logistream.core import gkr_replay as local

K0, K1 = D(2026, 12, 1), D(2026, 12, 2)
RULE = g.Rule("r", "*", K0, "UTC", "r-origin", "Verified",
              "age", "completed_years", 1, D.min)
OLD = g.Fact("m", "p", K0, "UTC", "m-origin", "Observed",
             "birth_month", (2000, 2), D.min)
WITHDRAW = g.Retraction("u", "p", K1, "UTC", "u-origin", "Observed", "m")
NEW = replace(OLD, rid="n", known_at=K1, evidence="n-origin", value=(2000, 3))
ALL, SOME = "every", "some"
DAYS = (
    (D(2000, 1, 31), (ALL, ALL, ALL, ALL)),
    (D(2000, 2, 28), (SOME, SOME, ALL, ALL)),
    (D(2000, 2, 29), ((0,), (0,), ALL, ALL)),
    (D(2100, 2, 28), ((100,), (99, 100), (99,), (99,))),
    (D(2100, 3, 31), ((100,), (100,), (100,), (100,))),
)
BUDGET = 100


def age_for_birth(birth, valid, policy):
    if birth > valid:
        return None
    month, day = birth.month, birth.day
    year = valid.year
    leap = year % 400 == 0 or (year % 4 == 0 and year % 100 != 0)
    if (month, day) == (2, 29) and not leap:
        month, day = (2, 28) if policy == "feb28" else (3, 1)
    return year - birth.year - ((valid.month, valid.day) < (month, day))


class MonthCorrectionTests(unittest.TestCase):
    def test_correction_matrix_and_bound_receipts(self):
        s = g.Store()
        for row in (RULE, OLD):
            s.append(row)
        visits = cells = 0
        for updated in (False, True):
            if updated:
                s.append(WITHDRAW)
                s.append(NEW)
            snap = local.pin(s)
            expected_log = (RULE, OLD, WITHDRAW, NEW) if updated else (RULE, OLD)
            for k in (K0, K1):
                corrected = updated and k == K1
                inputs = (RULE, WITHDRAW, NEW) if corrected else (RULE, OLD)
                deps = tuple(row.rid for row in inputs)
                birth_days = tuple(
                    D(2000, 3 if corrected else 2, day)
                    for day in range(1, 32 if corrected else 30)
                )
                for valid, answer in DAYS:
                    for i, policy in enumerate(("feb28", "mar1")):
                        q = g.Query("p", "age", valid, k,
                                    g.Context("UTC", leap_birthday=policy))
                        with self.subTest(updated=updated, known=k, valid=valid, policy=policy):
                            ages = {age_for_birth(b, valid, policy) for b in birth_days}
                            visits += len(birth_days)
                            cells += 1
                            value = (ALL if ages == {None} else SOME if None in ages
                                     else tuple(sorted(ages)))
                            self.assertEqual(value, answer[2 * corrected + i])
                            if value in (ALL, SOME):
                                result = g.Result(g.UNKNOWN, deps=deps, rule=("r", 1),
                                                  reason=f"query precedes {value} possible births")
                                if value == ALL:
                                    result = replace(result, reason="query precedes every possible birth")
                            else:
                                result = g.Result(g.VALUE, value, deps=deps, rule=("r", 1),
                                                  trust="Inferred")
                            bound = m.bind_month_age_v1(s, snap, q, BUDGET)
                            self.assertIsNotNone(bound)
                            self.assertEqual((bound.precision, bound.result, bound.inputs),
                                             ("month", result, inputs))
                            self.assertEqual(m.evaluate_month_age_v1(s, q, BUDGET), result)
                            self.assertEqual(m.replay_month_age_v1(s, snap, q, BUDGET, bound), result)
                            legacy = local.bind(s, snap, q, BUDGET)
                            self.assertEqual(g.evaluate(s, q, BUDGET).status, g.UNKNOWN)
                            self.assertIsNone(legacy.result.value)
                            self.assertIsNone(local.replay(s, snap, q, BUDGET, bound))
                            self.assertIsNone(m.replay_month_age_v1(s, snap, q, BUDGET, legacy))
                            self.assertEqual(tuple(s.log), expected_log)
                            if valid == DAYS[-1][0] and policy == "feb28":
                                if not updated and k == K1:
                                    old, old_snap = bound, snap
                                elif updated and k == K1:
                                    self.assertEqual(old.result.value, bound.result.value)
                                    self.assertNotEqual(old.inputs, bound.inputs)
                                    self.assertIsNone(m.bind_month_age_v1(s, old_snap, q, BUDGET))
                                    self.assertIsNone(m.replay_month_age_v1(s, old_snap, q, BUDGET, old))
                                    self.assertIsNone(m.replay_month_age_v1(s, snap, q, BUDGET, old))
                                    relabel = replace(old, snapshot=snap)
                                    self.assertIsNone(m.replay_month_age_v1(s, snap, q, BUDGET, relabel))
                                    stale_raw = replace(bound, inputs=old.inputs)
                                    self.assertIsNone(m.replay_month_age_v1(s, snap, q, BUDGET, stale_raw))
            self.assertEqual(tuple(s.log), expected_log)
        self.assertEqual((cells, visits), (40, 1180))

    def test_existing_day_api_remains_scalar_and_separate(self):
        s = g.Store()
        for row in (RULE, replace(OLD, attribute="birth_date", value=D(2000, 2, 29))):
            s.append(row)
        q = g.Query("p", "age", D(2100, 2, 28), K0,
                    g.Context("UTC", leap_birthday="mar1"))
        snap = local.pin(s)
        day = local.bind(s, snap, q, BUDGET)
        month = m.bind_month_age_v1(s, snap, q, BUDGET)
        self.assertIs(type(day.result.value), int)
        self.assertEqual(day.result.value, 99)
        self.assertEqual(local.replay(s, snap, q, BUDGET, day), day.result)
        self.assertEqual(month.result.value, (99,))
        self.assertIsNone(local.replay(s, snap, q, BUDGET, month))
        self.assertIsNone(m.replay_month_age_v1(s, snap, q, BUDGET, day))


if __name__ == "__main__":
    unittest.main()
