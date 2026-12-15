"""Synthetic boundary oracles for #87; do not read the host clock or zone."""
from dataclasses import astuple
from datetime import date, datetime, timedelta, timezone
import unittest
from unittest.mock import patch

from logistream.core.gkr import (
    CONDITIONAL, UNKNOWN, VALUE, Context, Event, Fact, Query, Rule, Store, evaluate,
)
from logistream.core.gkr_clock import query_at_utc_v1


UTC = timezone.utc
MIDNIGHT = datetime(2026, 12, 19, 15, tzinfo=UTC)  # Dec 20 at UTC+09:00
TICK = timedelta(microseconds=1)
KNOWN = date(2021, 1, 1)
ZONE = Context("UTC+09:00")


def query(instant, context=ZONE, known=KNOWN):
    return query_at_utc_v1("p", "age", valid_utc=instant, known_through=known, context=context)


class ClockBoundaryTests(unittest.TestCase):
    def test_all_minute_offsets_across_local_midnight(self):
        # Independent oracle: construct the UTC boundary backwards by integer
        # minute arithmetic. Neither astimezone nor a host time zone is used.
        for offset in range(-840, 841):
            hours, minutes = divmod(abs(offset), 60)
            sign = "-" if offset < 0 else "+"
            ctx = Context(f"UTC{sign}{hours:02d}:{minutes:02d}")
            for day, previous in ((date(2024, 3, 1), date(2024, 2, 29)),
                                  (date(2025, 1, 1), date(2024, 12, 31))):
                delta, minute = divmod(-offset, 1440)
                utc_day = date.fromordinal(day.toordinal() + delta)
                boundary = datetime(utc_day.year, utc_day.month, utc_day.day,
                                    minute // 60, minute % 60, tzinfo=UTC)
                for at, expected in ((boundary - TICK, previous), (boundary, day)):
                    self.assertEqual(query(at, ctx), Query("p", "age", expected, KNOWN, ctx), ctx)

    def test_evaluate_birthday_knowledge_cutoff_and_no_writes(self):
        store = Store()
        birth = date(2000, 12, 20)
        store.append(Rule("r", "*", birth, ZONE.tz, "fixture:r", "Verified",
                          "age", "completed_years", 1, birth))
        store.append(Fact("b", "p", KNOWN, ZONE.tz, "fixture:b", "Observed",
                          "birth_date", birth, birth))
        before = tuple(store.log)
        for at, years in ((MIDNIGHT - TICK, 25), (MIDNIGHT, 26)):
            result = evaluate(store, query(at))
            self.assertEqual((result.status, result.value, result.trust), (VALUE, years, "Inferred"))
            self.assertEqual(result.deps, ("r", "b"))
            self.assertEqual(evaluate(store, query(at, known=date(2020, 12, 31))).status, UNKNOWN)
        self.assertEqual(evaluate(store, query(MIDNIGHT, Context("UTC"))).status, UNKNOWN)
        self.assertEqual(tuple(store.log), before)

    def test_leap_birthday_policy_survives_clock_bridge_in_2100(self):
        # 2100 is a non-leap Gregorian year. With UTC-03:30, 03:30Z
        # is local midnight on both Feb 28 and Mar 1.
        birth = date(2096, 2, 29)
        feb28 = datetime(2100, 2, 28, 3, 30, tzinfo=UTC)
        mar1 = datetime(2100, 3, 1, 3, 30, tzinfo=UTC)
        zone = "UTC-03:30"
        store = Store()
        store.append(Rule("r", "*", birth, zone, "toy:rule", "Verified",
                          "age", "completed_years", 1, birth))
        store.append(Fact("b", "p", birth, zone, "toy:birth", "Observed",
                          "birth_date", birth, birth))
        before = tuple(store.log)

        for at, local, feb28_years, mar1_years in (
            (feb28 - TICK, date(2100, 2, 27), 3, 3),
            (feb28, date(2100, 2, 28), 4, 3),
            (mar1 - TICK, date(2100, 2, 28), 4, 3),
            (mar1, date(2100, 3, 1), 4, 4),
        ):
            for policy, years in (("feb28", feb28_years), ("mar1", mar1_years)):
                with self.subTest(at=at, policy=policy):
                    ctx = Context(zone, leap_birthday=policy)
                    q = query(at, ctx, birth)
                    self.assertEqual(q, Query("p", "age", local, birth, ctx))
                    result = evaluate(store, q)
                    self.assertEqual((result.status, result.value, result.deps, result.rule),
                                     (VALUE, years, ("r", "b"), ("r", 1)))
        self.assertEqual(tuple(store.log), before)

    def test_clock_cutover_and_late_renewal_do_not_rewrite_history(self):
        ctx = Context("UTC+05:45")
        start = date(2024, 12, 30)
        before_day = date(2024, 12, 31)
        expiry_and_old_cut = date(2025, 1, 1)
        new_cut = date(2025, 1, 2)
        # Handwritten midnight oracle: Dec 31 18:15Z == Jan 1 00:00 at +05:45.
        cutover = datetime(2024, 12, 31, 18, 15, tzinfo=UTC)
        just_before = cutover - TICK

        contract = Store()
        rule = Rule("r", "*", start, ctx.tz, "toy:rule", "Verified",
                    "contract", "contract_status", 1, start)
        sign = Event("s", "toy", start, ctx.tz, "toy:signed", "Observed",
                     "sign", start, (("term_days", 2),))
        renewal = Event("u", "toy", new_cut, ctx.tz, "toy:late-renewal", "Observed",
                        "renew", expiry_and_old_cut, (("term_days", 2),))
        contract.append(rule)
        contract.append(sign)

        def raw_rows():
            return tuple((type(row), astuple(row)) for row in contract.log)

        def check(at, valid, known, wanted, deps):
            before = raw_rows()
            with patch.object(contract, "append", side_effect=AssertionError("query appended")):
                q = query_at_utc_v1("toy", "contract", valid_utc=at,
                                    known_through=known, context=ctx)
                self.assertEqual((q.t_valid, q.t_known), (valid, known))
                result = evaluate(contract, q)
            self.assertEqual(raw_rows(), before)
            self.assertEqual(result.rule, ("r", 1))
            self.assertEqual(result.trust, "Inferred")
            self.assertEqual((result.status, result.value, result.deps),
                             (CONDITIONAL, wanted, deps))
            self.assertEqual(result.assumptions,
                             ("no unrecorded cancel/renew/sign events up to " + valid.isoformat(),))
            return result

        old_rows = raw_rows()
        recorded_then = (
            check(just_before, before_day, expiry_and_old_cut, "active", ("r", "s")),
            check(cutover, expiry_and_old_cut, expiry_and_old_cut, "inactive", ("r", "s")),
        )
        self.assertEqual(raw_rows(), old_rows)
        contract.append(renewal)
        new_rows = old_rows + ((type(renewal), astuple(renewal)),)
        self.assertEqual(raw_rows(), new_rows)
        replay_then = (
            check(just_before, before_day, expiry_and_old_cut, "active", ("r", "s")),
            check(cutover, expiry_and_old_cut, expiry_and_old_cut, "inactive", ("r", "s")),
        )
        self.assertEqual(replay_then, recorded_then)
        check(just_before, before_day, new_cut, "active", ("r", "s"))
        check(cutover, expiry_and_old_cut, new_cut, "active", ("r", "s", "u"))
        self.assertEqual(raw_rows(), new_rows)

    def test_zero_offset_labels_do_not_share_records(self):
        day = date(2026, 12, 20)
        instant = datetime(2026, 12, 20, tzinfo=UTC)
        for saved, other in (("UTC", "UTC+00:00"), ("UTC+00:00", "UTC")):
            with self.subTest(saved=saved, other=other):
                store = Store()
                store.append(Fact("f", "p", day, saved, "toy:reading", "Observed",
                                  "count", 7, day))
                same, different = [
                    query_at_utc_v1("p", "count", valid_utc=instant,
                                    known_through=day, context=Context(label))
                    for label in (saved, other)
                ]
                self.assertEqual((same.t_valid, different.t_valid), (day, day))
                match = evaluate(store, same)
                self.assertEqual((match.status, match.value, match.deps), (VALUE, 7, ("f",)))
                mismatch = evaluate(store, different)
                self.assertEqual((mismatch.status, mismatch.value), (UNKNOWN, None))

    def test_no_implicit_clocks_or_dst(self):
        for at in (None, KNOWN, "2026-12-19T15:00:00Z", MIDNIGHT.replace(tzinfo=None),
                   MIDNIGHT.replace(fold=1), MIDNIGHT.replace(tzinfo=timezone(timedelta(hours=1)))):
            with self.subTest(at=at), self.assertRaises(ValueError):
                query(at)
        for zone in ("Asia/Tokyo", "America/New_York", "Fixture/Local_Zone"):
            with self.subTest(zone=zone):
                context = Context(zone)  # A date-only label, not a conversion rule.
                with self.assertRaises(ValueError):
                    query(MIDNIGHT, context)
        with self.assertRaises(ValueError):
            query(MIDNIGHT, None)
        for known in (None, MIDNIGHT, "2021-01-01"):
            with self.assertRaises(ValueError):
                query(MIDNIGHT, known=known)
        with self.assertRaises(ValueError):
            Query("p", "age", MIDNIGHT, KNOWN, ZONE)

    def test_calendar_limits(self):
        for instant, zone, expected in (
            (datetime.min.replace(tzinfo=UTC), "UTC-00:01", date.min),
            (datetime.max.replace(tzinfo=UTC), "UTC+00:01", date.max),
        ):
            self.assertEqual(query(instant, Context("UTC")).t_valid, expected)
            with self.assertRaises(ValueError):
                query(instant, Context(zone))
