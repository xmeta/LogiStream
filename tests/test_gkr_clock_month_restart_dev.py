"""Integration controls around the published two-commit synthetic archive."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import json
import subprocess
import unittest

from reproduction import gkr_clock_month_restart_dev as clock
from reproduction.gkr_month_restart_dev import encode
from tests.test_gkr_month_restart_dev import PYTHON, ROOT, ROWS, SHA


class ClockMonthRestartTests(unittest.TestCase):
    def setUp(self):
        self.raw = encode(ROWS)
        self.t = datetime(2026, 12, 19, 15, 30, tzinfo=timezone.utc)
        self.a = clock.Clock("synthetic-a", self.t, 480, 540)
        self.r = clock.Request(self.a, self.t, date(2026, 12, 2), SHA, 4)

    def result(self, request):
        bound = clock.bind(self.raw, request, request.clock)
        self.assertIsNotNone(bound)
        return bound

    def test_boundary_correction_and_two_real_commit_cuts(self):
        for end in (2, 4):
            for known in (1, 2):
                for at, day in ((self.t - timedelta(microseconds=1), 19), (self.t, 20)):
                    with self.subTest(end=end, known=known, day=day):
                        r = replace(self.r, commit_end=end, valid_utc=at,
                                    known_through=date(2026, 12, known))
                        prev = self.result(r)
                        fresh = clock.recheck(self.raw, r, self.a, prev)
                        self.assertIsNotNone(fresh)
                        self.assertIsNot(prev, fresh)
                        self.assertIsNot(prev.inputs[0], fresh.inputs[0])
                        corrected = end == 4 and known == 2
                        rows = (ROWS[0], *ROWS[2:]) if corrected else ROWS[:2]
                        self.assertEqual(fresh.query.t_valid.day, day)
                        self.assertEqual(fresh.query.t_known.day, known)
                        self.assertEqual(fresh.result.value,
                                         (25 if day == 19 else 26,) if corrected else (25, 26))
                        self.assertEqual(fresh.inputs, rows)
                        self.assertEqual(fresh.result.deps, tuple(row.rid for row in rows))

    def test_rule_content_and_equal_result_across_versions(self):
        same_label_different_content = replace(self.a, after_minutes=480)
        self.assertIsNone(clock.bind(self.raw, self.r, same_label_different_content))
        old = self.result(self.r)
        other_day = self.result(replace(self.r, clock=same_label_different_content))
        self.assertEqual(other_day.result.value, (25,))
        self.assertIsNone(clock.recheck(self.raw, other_day.request,
                                        same_label_different_content, old))
        # Later UTC: both offsets give Dec 20 and exactly the same support.
        old = self.result(replace(self.r, valid_utc=self.t + timedelta(hours=2)))
        rule_b = replace(same_label_different_content, version="synthetic-b")
        new = self.result(replace(old.request, clock=rule_b))
        self.assertEqual(old.query, new.query)
        self.assertEqual(old.result, new.result)
        self.assertEqual(old.inputs, new.inputs)
        self.assertIsNone(clock.recheck(self.raw, new.request, self.a, old))
        self.assertIsNone(clock.recheck(self.raw, new.request, rule_b, old))
        self.assertIsNotNone(clock.recheck(self.raw, new.request, rule_b, new))
        renamed = replace(self.a, version="synthetic-c")
        self.assertIsNone(clock.recheck(self.raw, replace(old.request, clock=renamed),
                                        renamed, old))

    def test_bad_scope_and_cross_cut_receipts(self):
        old = self.result(replace(self.r, commit_end=2))
        self.assertIsNone(clock.recheck(self.raw, self.r, self.a, old))
        for r in (replace(self.r, valid_utc=self.t.replace(tzinfo=None)),
                  replace(self.r, valid_utc=self.t.replace(fold=1)),
                  replace(self.r, known_through=self.t),
                  replace(self.r, archive_digest="0" * 64),
                  replace(self.r, commit_end=3),
                  replace(self.r, clock=replace(self.a, after_minutes=True)),
                  replace(self.r, clock=replace(self.a, switch_utc=self.t.replace(fold=1))),
                  replace(self.r, clock=replace(self.a, switch_utc=self.t.replace(tzinfo=None))),
                  replace(self.r, clock=replace(self.a, switch_utc=self.t.astimezone(
                      timezone(timedelta(hours=1))))),
                  replace(self.r, clock=replace(self.a, before_minutes=841))):
            self.assertIsNone(clock.bind(self.raw, r, r.clock))
        self.assertIsNone(clock.bind(self.raw[:-1], self.r, self.a))

    def test_fresh_process_gets_source_only(self):
        code = """
import json
import sys
from datetime import date, datetime
from reproduction import gkr_clock_month_restart_dev as c
switch = datetime.fromisoformat("2026-12-19T15:30:00+00:00")
expected = c.Clock("synthetic-a", switch, 480, 540)
clock = c.Clock(sys.argv[2], datetime.fromisoformat(sys.argv[3]), 480, 540)
request = c.Request(expected, switch,
                    date(2026, 12, 2), sys.argv[1], 4)
bound = c.bind(sys.stdin.buffer.read(4097), request, clock)
print(json.dumps(None if bound is None else (bound.result.value, bound.result.deps)))
"""
        for version, switch, want in (
                ("synthetic-a", self.t, [[26], ["r", "u", "d"]]),
                ("previous-clock", self.t, None),
                ("synthetic-a", self.t + timedelta(minutes=1), None)):
            child = subprocess.run(PYTHON + ["-c", code, SHA, version, switch.isoformat()], cwd=ROOT,
                                   input=self.raw, capture_output=True, check=True, timeout=30)
            self.assertEqual(json.loads(child.stdout), want)

    def test_same_label_offsets_different_transition(self):
        delayed = replace(self.a, switch_utc=self.t + timedelta(minutes=1))
        for at, same in ((self.t, False), (self.t + timedelta(hours=2), True)):
            with self.subTest(at=at):
                r = replace(self.r, valid_utc=at)
                first = self.result(r)
                new = self.result(replace(r, clock=delayed))
                self.assertEqual(first.inputs, new.inputs)
                self.assertEqual(first.query == new.query, same)
                self.assertEqual(first.result == new.result, same)
                self.assertIsNone(clock.bind(self.raw, r, delayed))
                self.assertIsNone(clock.recheck(self.raw, new.request, delayed, first))
                self.assertIsNotNone(clock.recheck(self.raw, new.request, delayed, new))
