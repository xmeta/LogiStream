"""Independent expected cells for caller-defined finite UTC age views."""
from dataclasses import replace
from datetime import date
import unittest
from unittest.mock import patch

from logistream.core import gkr as g, gkr_replay as replay
from reproduction.gkr_finite_age_view_dev import AgeView
from reproduction.gkr_view_dev import affected, batches


def day(n):
    return date(2024, 3, n)


def query(person, valid, known):
    return g.Query(person, "age", day(valid), day(known), g.Context("UTC"))


class FiniteAgeViewTests(unittest.TestCase):
    def setUp(self):
        initial, (birth,), *_ = batches()
        self.rule, self.other = initial
        self.birth = replace(birth, rid="br", entity="r", status="Observed")
        self.store = g.Store()
        for row in (self.rule, self.other, self.birth):
            self.store.append(row)
        self.fixed = query("r", 4, 4)
        self.earlier = query("r", 4, 2)
        self.unrelated = query("q", 4, 4)
        self.missing = query("s", 4, 4)
        self.queries = (self.unrelated, self.fixed, self.earlier, self.missing)
        self.old = replay.pin(self.store)
        self.view = AgeView(self.store, self.old, self.queries)

    def advance(self, delta, selected):
        previous = self.old
        for row in delta:
            self.store.append(row)
        current = replay.pin(self.store)
        self.assertIsNone(self.view.read(previous, self.fixed))
        with patch.object(g, "evaluate", wraps=g.evaluate) as measured:
            res = self.view.advance(previous, current)
            self.assertEqual((res.status, res.selected), ("UPDATED", selected))
            self.assertEqual(tuple(c.args[1] for c in measured.call_args_list), selected)
        rebuilt = g.Store()
        for row in self.store.log:
            rebuilt.append(row)
        for q in self.queries:
            full = g.evaluate(rebuilt, q)
            k = self.view.read(current, q)
            self.assertEqual(k.result, full)
            self.assertEqual(k.origins, tuple(rebuilt._ids[rid] for rid in full.deps))
            self.assertIsNone(self.view.read(previous, q))
        self.assertEqual(self.view.advance(previous, current).status, "UNKNOWN")
        self.old = current
        return current

    def test_outside_grid_same_value_withdrawal_and_missing_recovery(self):
        before = self.view.read(self.old, self.fixed)
        self.assertEqual((before.result.value, before.result.deps), (23, ("v1", "br")))
        self.assertEqual(self.view.read(self.old, self.missing).result.status, "UNKNOWN")
        q_ref = self.view.read(self.old, self.unrelated)
        removed = g.Retraction("withdraw", "r", day(3), "UTC", "review", "Observed", "br")
        correction = replace(self.birth, rid="corrected", evidence="new origin", known_at=day(3))
        discovered = replace(self.birth, rid="discovered", entity="s", known_at=day(4))
        self.assertEqual(affected(tuple(self.store.log), (removed, correction, discovered)), set())
        now = self.advance((removed, correction, discovered), (self.fixed, self.missing))
        self.assertEqual(self.view.read(now, self.fixed).result.deps, ("v1", "withdraw", "corrected"))
        self.assertEqual(self.view.read(now, self.fixed).result.value, 23)
        self.assertEqual(self.view.read(now, self.missing).result.deps, ("v1", "discovered"))
        self.assertEqual(self.view.read(now, self.earlier), before)
        self.assertIs(self.view.read(now, self.unrelated), q_ref)

    def test_insert_and_withdraw_in_one_suffix(self):
        temporary = g.RuleException("temp", "s", day(3), "UTC", "exception", "Observed",
                                    "age", 42, day(3), day(5))
        cancel = g.Retraction("cancel", "s", day(4), "UTC", "withdrawal", "Observed", "temp")
        now = self.advance((temporary, cancel), (self.missing,))
        observed = self.view.read(now, self.missing).result
        self.assertEqual((observed.status, observed.deps), ("UNKNOWN", ("v1", "cancel")))

    def test_conflict_and_boundaries(self):
        conflict = replace(self.birth, rid="conflict", value=date(2001, 3, 5), known_at=day(3),
                           valid_from=day(4), valid_to=day(5))
        now = self.advance((conflict,), (self.fixed,))
        self.assertEqual(self.view.read(now, self.fixed).result.status, "UNKNOWN")
        self.assertIn("conflicting birth_date", self.view.read(now, self.fixed).result.reason)
        self.assertEqual(self.view.read(now, self.earlier).result.value, 23)
        invalid = replace(conflict, rid="unsupported", known_at=day(4), tz="UTC+01:00")
        self.store.append(invalid)
        self.assertEqual(self.view.advance(now, replay.pin(self.store)).status, "UNKNOWN")
        self.assertIsNone(self.view.read(now, self.fixed))

    def test_owner_stale_pin_and_rewritten_prefix(self):
        other = g.Store()
        for row in self.store.log:
            other.append(row)
        self.assertEqual(self.view.advance(self.old, replay.pin(other)).status, "UNKNOWN")
        self.assertEqual(self.view.advance(self.old, self.old).status, "UNKNOWN")
        rewritten = replace(self.birth, evidence="other premise")
        self.store.log[-1] = rewritten
        self.store._ids[rewritten.rid] = rewritten
        self.store.append(replace(self.birth, rid="new", entity="s", known_at=day(4)))
        self.assertEqual(self.view.advance(self.old, replay.pin(self.store)).status, "UNKNOWN")
        self.assertIsNone(self.view.read(self.old, self.fixed))

    def test_rules_use_conservative_known_day_scope(self):
        v2 = replace(self.rule, rid="v2", version=2, known_at=day(3), effective_from=day(5))
        self.advance((v2,), (self.unrelated, self.fixed, self.missing))
