from dataclasses import replace
from datetime import date, timedelta
import unittest
from unittest.mock import patch

from logistream.core import gkr as g, gkr_replay as replay
from reproduction.gkr_finite_age_view_dev import AgeView
from reproduction.gkr_scheduled_age_view_dev import ScheduledAgeView


D = date.fromisoformat
START = D("2024-03-04")
BIRTHDAY = D("2024-04-01")
END = D("2024-05-01")
QUERY = g.Query("p", "age", START, START, g.Context("UTC"))
RULE = g.Rule("r", "*", D("2024-01-01"), "UTC", "rule", "Verified",
              "age", "completed_years", 1, D("2000-01-01"))
BIRTH = g.Fact("b", "p", D("2024-01-01"), "UTC", "original", "Observed",
               "birth_date", D("2000-04-01"), D("2000-01-01"), None)
WITHDRAW = g.Retraction("w", "p", START, "UTC", "withdrawal", "Observed", "b")
FIX = replace(BIRTH, rid="fixed", evidence="new origin", known_at=START)


def rebuilt(rows):
    store = g.Store()
    for row in rows:
        store.append(row)
    return store


class ScheduledAgeViewTests(unittest.TestCase):
    def setUp(self):
        self.store = rebuilt((RULE, BIRTH))
        self.old = replay.pin(self.store)

    def test_same_age_and_next_day_do_not_reuse_old_evidence(self):
        view = ScheduledAgeView(self.store, self.old, QUERY, END)
        before = view.read(self.old)
        self.assertEqual((before.current.result.value, before.schedule.at), (23, BIRTHDAY))
        self.assertEqual(before.current.origins, (RULE, BIRTH))
        self.store.append(WITHDRAW)
        self.store.append(FIX)
        new = replay.pin(self.store)
        self.assertIsNone(view.read(self.old))
        self.assertIsNone(view.read(new))
        update = view.advance(self.old, new)
        self.assertEqual((update.status, update.selected), ("UPDATED", (QUERY,)))
        after = view.read(new)
        self.assertIs(after.snapshot, new)
        self.assertIsNone(view.read(self.old))
        self.assertEqual((after.current.result.value, after.schedule.at), (23, BIRTHDAY))
        self.assertEqual(after.current.origins, (RULE, WITHDRAW, FIX))

        rows = (RULE, BIRTH, WITHDRAW, FIX)
        reference = rebuilt(rows)
        self.assertEqual(after.current.result, g.evaluate(reference, QUERY))
        from_day = (BIRTHDAY - START).days
        self.assertTrue(all(g.evaluate(reference, replace(
            QUERY, t_valid=START + timedelta(days=i))) == after.current.result
            for i in range(from_day)))
        self.assertEqual(g.evaluate(reference, replace(QUERY, t_valid=BIRTHDAY)).value, 24)
        for witness in (after.schedule.before, after.schedule.after):
            self.assertIs(witness.snapshot, new)
            self.assertEqual(witness.result, g.evaluate(reference, witness.query))
            self.assertEqual(replay.replay(self.store, new, witness.query, 10_000, witness),
                             witness.result)
        self.assertEqual(tuple(self.store.log), rows)
        self.assertEqual(replay.pin(self.store).contents, new.contents)

    def test_no_change_through_is_a_valid_pair_under_new_pin(self):
        view = ScheduledAgeView(self.store, self.old, QUERY, D("2024-03-31"))
        # Later than the fixed knowledge day: no cell needs local recomputation.
        self.store.append(replace(FIX, known_at=D("2024-03-05")))
        new = replay.pin(self.store)
        update = view.advance(self.old, new)
        self.assertEqual((update.status, update.selected), ("UPDATED", ()))
        row = view.read(new)
        self.assertEqual(row.current.origins, (RULE, BIRTH))
        self.assertEqual((row.schedule.status, row.schedule.at), ("NO_CHANGE_THROUGH", None))
        self.assertIs(row.schedule.before.snapshot, new)
        self.assertIsNone(view.read(self.old))

    def test_plan_failure_never_advances_the_owned_age_view(self):
        view = ScheduledAgeView(self.store, self.old, QUERY, END)
        other = rebuilt((RULE, BIRTH, WITHDRAW, FIX))
        foreign = replay.pin(other)
        with patch.object(AgeView, "advance", autospec=True,
                          side_effect=AgeView.advance) as advanced:
            self.assertEqual(view.advance(self.old, foreign).status, "UNKNOWN")
            advanced.assert_not_called()
        self.assertIsNone(view.read(foreign))
        self.assertIs(view.read(self.old).snapshot, self.old)

        # Planning can also succeed where the legacy advance refuses: no append.
        equivalent = replay.pin(self.store)
        with patch.object(AgeView, "advance", autospec=True,
                          side_effect=AgeView.advance) as advanced:
            self.assertEqual(view.advance(self.old, equivalent).status, "UNKNOWN")
            advanced.assert_called_once()
        self.assertIsNone(view.read(equivalent))
        self.assertIs(view.read(self.old).snapshot, self.old)
        for row in (WITHDRAW, FIX):
            self.store.append(row)
        new = replay.pin(self.store)
        self.assertEqual(view.advance(self.old, new).status, "UPDATED")
        self.assertIs(view.read(new).snapshot, new)
