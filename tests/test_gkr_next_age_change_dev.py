from dataclasses import replace
from datetime import date, timedelta
from unittest import TestCase

from logistream.core import gkr as g, gkr_replay as replay
from reproduction.gkr_next_age_change_dev import AgeSchedule


D = date.fromisoformat
UTC = g.Context("UTC")


def base():
    return g.Store()


def rule(store, rid, version, effective, known="2024-01-01"):
    store.append(g.Rule(rid, "*", D(known), "UTC", rid, "Verified",
                        "age", "completed_years", version, D(effective)))


def birth(store, rid, when, start="2000-01-01", end=None, known="2024-01-01",
          trust="Verified"):
    store.append(g.Fact(rid, "p", D(known), "UTC", rid, trust,
                        "birth_date", D(when), D(start), D(end) if end else None))


def withdraw(store, rid, target, entity="p", known="2024-01-01"):
    store.append(g.Retraction(rid, entity, D(known), "UTC", rid, "Verified", target))


def semantic(result, day):
    # Independent day-grid oracle; native date echoes are presentation only.
    reason = result.reason
    if reason in (f"no birth_date known for {day}", f"no age known for {day}",
                  f"no rule version effective at {day}"):
        reason = reason.rsplit(" ", 1)[0]
    return (result.status, result.value, reason, result.assumptions,
            result.deps, result.rule, result.trust, result.kind)


class NextAgeChange(TestCase):
    def grid(self, store, start, end, day, *, known="2024-01-01", context=UTC):
        q = g.Query("p", "age", D(start), D(known), context)
        pin = replay.pin(store)
        result = AgeSchedule(store, pin, q, D(end)).read(store, pin)
        previous = None
        expected = None
        for j in range((D(end) - D(start)).days + 1):
            t = D(start) + timedelta(days=j)
            r = g.evaluate(store, replace(q, t_valid=t))
            sig = semantic(r, t)
            if previous is not None and sig != previous:
                expected = t
                break
            previous = sig
        self.assertEqual(expected, D(day) if day else None)
        self.assertEqual(result.at, expected)
        self.assertEqual(result.status, "CHANGE" if day else "NO_CHANGE_THROUGH")
        for witness in (result.before, result.after):
            if witness is not None:
                r = g.evaluate(store, witness.query)
                self.assertEqual(witness.result, r)
                self.assertEqual(replay.replay(store, pin, witness.query, 10_000, witness), r)
                self.assertEqual(witness.inputs, tuple(
                    (rid, store._ids[rid].evidence, store._ids[rid].status) for rid in r.deps))
        return result

    def test_anniversaries_and_leap_policy(self):
        store = base()
        rule(store, "r", 1, "2020-01-01")
        birth(store, "b", "2000-02-29")
        for policy, day in (("feb28", "2025-02-28"), ("mar1", "2025-03-01")):
            r = self.grid(store, "2025-01-01", "2025-03-03", day,
                          context=replace(UTC, leap_birthday=policy))
            self.assertEqual((r.before.result.value, r.after.result.value, r.evaluated),
                             (24, 25, 2))
        self.grid(store, "2024-02-27", "2024-03-01", "2024-02-29")

    def test_future_birth_and_no_change_bound(self):
        store = base()
        rule(store, "r", 1, "2020-01-01")
        birth(store, "b", "2024-03-02")
        r = self.grid(store, "2024-02-01", "2024-03-02", "2024-03-02")
        self.assertEqual((r.before.result.status, r.after.result.value), ("UNKNOWN", 0))
        self.assertEqual(self.grid(store, "2024-02-01", "2024-03-01", None).evaluated, 1)
        empty = self.grid(base(), "2024-02-01", "2024-03-01", None)
        self.assertEqual((empty.evaluated, empty.before.result.status), (1, "UNKNOWN"))

    def test_equal_birth_different_half_open_support_and_trust(self):
        store = base()
        rule(store, "r", 1, "2020-01-01")
        birth(store, "b1", "2000-01-01", end="2024-03-04")
        birth(store, "b2", "2000-01-01", start="2024-03-04", trust="Hypothesis")
        r = self.grid(store, "2024-03-01", "2024-03-07", "2024-03-04")
        self.assertEqual((r.before.result.value, r.after.result.value), (24, 24))
        self.assertEqual((r.before.result.deps, r.after.result.deps),
                         (("r", "b1"), ("r", "b2")))
        self.assertEqual(r.after.result.status, "CONDITIONAL")
        self.assertNotEqual(r.before.result.trust, r.after.result.trust)

    def test_rule_effective_and_override_both_edges(self):
        store = base()
        rule(store, "r1", 1, "2024-03-02")
        rule(store, "r2", 2, "2024-03-07")
        birth(store, "b", "2000-01-01")
        store.append(g.RuleException("x", "p", D("2024-01-01"), "UTC", "override",
                                     "Verified", "age", 24, D("2024-03-04"), D("2024-03-06")))
        for start, day in (("2024-02-25", "2024-03-02"), ("2024-03-02", "2024-03-04"),
                           ("2024-03-04", "2024-03-06"), ("2024-03-06", "2024-03-07")):
            self.grid(store, start, "2024-03-09", day)

    def test_withdrawn_record_boundary_and_late_arrival_invalidate(self):
        store = base()
        rule(store, "r", 1, "2020-01-01")
        birth(store, "b", "2000-01-01", start="2024-03-04")
        withdraw(store, "w", "b")
        r = self.grid(store, "2024-03-01", "2024-03-07", "2024-03-04")
        self.assertEqual((r.before.result.status, r.after.result.status), ("UNKNOWN", "UNKNOWN"))
        self.assertEqual((r.before.result.deps, r.after.result.deps), (("r",), ("r", "w")))
        pin = replay.pin(store)
        q = g.Query("p", "age", D("2024-03-01"), D("2024-01-01"), UTC)
        old = AgeSchedule(store, pin, q, D("2024-03-07"))
        birth(store, "late", "2000-01-01", known="2024-03-03")
        self.assertEqual(old.read(store, pin).status, "UNKNOWN")
        self.assertEqual(old.read(store, replay.pin(store)).status, "UNKNOWN")
        self.grid(store, "2024-03-01", "2024-03-07", "2024-03-04")
        r = self.grid(store, "2024-03-01", "2024-03-07", "2024-03-04", known="2024-03-03")
        self.assertEqual((r.before.result.value, r.after.result.value), (24, 24))
        self.assertEqual(r.after.result.deps, ("r", "w", "late"))

    def test_invalid_scope_horizon_and_pin(self):
        store = base()
        pin = replay.pin(store)
        q = g.Query("p", "age", D("2024-03-01"), D("2024-01-01"), UTC)
        for scope, end, p in ((q, D("2035-03-01"), pin),
                              (q, D("2024-02-29"), pin),
                              (q, D("2024-03-10"), replace(pin, owner=None)),
                              (replace(q, context=g.Context("UTC+00:00")), D("2024-03-10"), pin)):
            self.assertEqual(AgeSchedule(store, p, scope, end).read(store, p).status, "UNKNOWN")
        old = AgeSchedule(store, pin, q, D("2024-03-01"))
        other = base()
        self.assertEqual(old.read(other, replay.pin(other)).status, "UNKNOWN")

    def test_native_context_fields_must_be_replayable(self):
        class Text(str):
            pass

        store = base()
        pin = replay.pin(store)
        q = g.Query("p", "age", D("2024-03-01"), D("2024-01-01"), UTC)
        for context in (g.Context("UTC", calendar=Text("gregorian")),
                        g.Context("UTC", leap_birthday=Text("feb28"))):
            with self.subTest(context=context):
                bad = replace(q, context=context)
                self.assertEqual(g.evaluate(store, bad), g.evaluate(store, q))
                self.assertIsNone(replay.bind(store, pin, bad, 10_000))
                r = AgeSchedule(store, pin, bad, D("2024-03-10")).read(store, pin)
                self.assertEqual((r.status, r.before, r.after), ("UNKNOWN", None, None))
