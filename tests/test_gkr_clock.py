"""Synthetic boundary oracles for #87; do not read the host clock or zone."""
from datetime import date, datetime, timedelta, timezone
import unittest

from logistream.core.gkr import Context, Fact, Query, Rule, Store, UNKNOWN, VALUE, evaluate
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

    def test_no_implicit_clocks_or_dst(self):
        for at in (None, KNOWN, "2026-12-19T15:00:00Z", MIDNIGHT.replace(tzinfo=None),
                   MIDNIGHT.replace(fold=1), MIDNIGHT.replace(tzinfo=timezone(timedelta(hours=1)))):
            with self.subTest(at=at), self.assertRaises(ValueError):
                query(at)
        for zone in ("Asia/Tokyo", "America/New_York", "UTC+14:01", "UTC-14:01",
                     "UTC-00:00", "UTC+09:60", "UTC+９９:００", "UTC+０９:００"):
            with self.subTest(zone=zone), self.assertRaises(ValueError):
                query(MIDNIGHT, Context(zone))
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
