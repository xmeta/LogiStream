from dataclasses import replace
from datetime import date as D
import os
import subprocess
import sys
import unittest
from unittest import TestCase, main

from logistream.core import gkr as g
from reproduction import gkr_age_wire_dev as wire
from reproduction import gkr_fixed_offset_replay_dev as fixed

K0, K1 = D(2026, 12, 1), D(2026, 12, 2)
RULE = g.Rule("r", "*", K0, "UTC", "r-origin", "Verified",
              "age", "completed_years", 1, D.min)
OLD = g.Fact("m", "p", K0, "UTC", "m-origin", "Observed",
             "birth_month", (2000, 2), D.min)
U = g.Retraction("u", "p", K1, "UTC", "u-origin", "Observed", "m")
NEW = replace(OLD, rid="n", known_at=K1, evidence="n-origin", value=(2000, 3))
DAYS = tuple(D.fromisoformat(d) for d in (
    "2000-01-31", "2000-02-28", "2000-02-29", "2100-02-28", "2100-03-31"))


def fixture(rows, day, known, leap, cut, label="UTC", offset=0, instant=None):
    raw = wire.canonical(wire.encode(rows))
    scope = dict(digest=wire.sha256(raw).hexdigest(), ends=[2, len(rows)] if len(rows)>2 else [2],
                 selected=cut, entity="p", valid_utc=instant or day.isoformat()+"T12:00:00+00:00",
                 known_through=known.isoformat(), clock=dict(version="fixed",
                     switch_utc="2026-12-19T23:30:00+00:00", before=offset, after=offset),
                 tz=label, calendar="gregorian", leap=leap, budget=100)
    return raw, dict(mode=fixed.MODE, scope=scope)


def age(b, day, policy):
    if b > day:
        return None
    md = b.month, b.day
    y = day.year
    if md == (2, 29) and (y % 4 or (y % 100 == 0 and y % 400)):
        md = (2, 28) if policy == "feb28" else (3, 1)
    return y - b.year - ((day.month, day.day) < md)


class FixedOffsetTests(TestCase):
    def test_archive_matrix(self):
        candidates = visits = 0
        compare = {}
        for cut in (2, 4):
            for k in (K0, K1):
                changed = cut == 4 and k == K1
                evidence = (RULE, U, NEW) if changed else (RULE, OLD)
                month, days = (3,31) if changed else (2,29)
                for day in DAYS:
                    for leap in ("feb28", "mar1"):
                        raw, a = fixture((RULE,OLD,U,NEW),day,k,leap,cut)
                        reply = fixed.derive(raw,a)
                        self.assertEqual(fixed.check(raw,a,reply),reply)
                        out = wire.parse(reply)["reply"]
                        ages = {age(D(2000,month,n),day,leap) for n in range(1,days+1)}
                        visits += days
                        candidates += 1
                        self.assertEqual(out["valid_day"],day.isoformat())
                        self.assertEqual(out["precision"],"month")
                        self.assertEqual(out["sources"],wire.parse(wire.canonical(wire.encode(evidence))))
                        self.assertEqual(out["result"]["deps"],[r.rid for r in evidence])
                        if None in ages:
                            self.assertEqual((out["result"]["status"],out["result"]["value"]),
                                             ("UNKNOWN",None))
                            reason = ("every possible birth" if ages == {None}
                                      else "some possible births")
                            self.assertIn(reason,out["result"]["reason"])
                        else:
                            self.assertEqual((out["result"]["status"],out["result"]["value"],
                                              out["result"]["trust"]),
                                             ("VALUE",sorted(ages),"Inferred"))
                        if day == DAYS[-1] and leap == "feb28":
                            compare[cut,k] = (a,reply)
        self.assertEqual((candidates,visits),(40,1180))
        a, recent = compare[4,K1]
        self.assertEqual(wire.parse(recent)["reply"]["result"]["value"],[100])
        for prior in (compare[2,K1][1],compare[4,K0][1]):
            self.assertEqual(wire.parse(prior)["reply"]["result"]["value"],[100])
            self.assertIsNone(fixed.check(raw,a,prior))

    def test_explicit_mode_both_offsets_and_labels(self):
        for label,offset in (("UTC",0),("UTC+01:00",60)):
            rows = tuple(replace(row,tz=label) for row in (RULE,OLD))
            for i,instant in enumerate(("2026-12-19T23:29:59.999999+00:00",
                                         "2026-12-19T23:30:00+00:00")):
                raw,a = fixture(rows,DAYS[0],K0,"feb28",2,label,offset,instant)
                good = fixed.derive(raw,a)
                self.assertEqual(fixed.check(raw,a,good),good)
                self.assertEqual(wire.parse(good)["reply"]["valid_day"],
                                 "2026-12-19" if offset==0 else "2026-12-20")
                scope = dict(a["scope"],clock=dict(a["scope"]["clock"],before=0,after=60))
                old = wire.derive(raw,scope)
                self.assertEqual(wire.check(raw,scope,old),old)
                self.assertEqual(wire.parse(old)["valid_day"],
                                 "2026-12-19" if i==0 else "2026-12-20")
                with self.assertRaises(ValueError):
                    fixed.derive(raw,dict(a,scope=scope))
                self.assertIsNone(fixed.check(raw,dict(a,scope=scope),good))
                self.assertIsNone(fixed.check(raw,a,wire.derive(raw,a["scope"])))
                self.assertIsNone(fixed.check(raw,dict(a,mode="legacy"),good))
        raw,a = fixture((RULE,OLD),DAYS[-1],K0,"feb28",2)
        good = fixed.derive(raw,a)
        bare = wire.derive(raw,a["scope"])
        wrapped = wire.canonical({"mode":fixed.MODE,"reply":wire.parse(bare)})
        self.assertEqual(wrapped, good)
        self.assertEqual(fixed.check(raw,a,wrapped), good)
        incompatible = dict(a,scope=dict(a["scope"],tz="UTC+00:00"))
        with self.assertRaises(ValueError):
            fixed.derive(raw,incompatible)
        self.assertIsNone(fixed.check(raw,incompatible,good))

    def test_invalid_fixed_declarations(self):
        raw, a = fixture((RULE, OLD), DAYS[-1], K0, "feb28", 2)
        good = fixed.derive(raw, a)
        scope = a["scope"]
        for label in ("Fixture", "UTC-00:00", "UTC+00:60", True, None):
            bad = dict(a, scope=dict(scope, tz=label))
            self.assertIsNone(fixed.check(raw, bad, good))
            with self.assertRaises((TypeError, ValueError)):
                fixed.derive(raw, bad)
        for value in (False, 0.0, "0", None):
            bad = dict(a, scope=dict(scope, clock=dict(scope["clock"], before=value)))
            with self.assertRaises(ValueError):
                fixed.derive(raw, bad)

    def test_fixed_outer_frame_limit(self):
        label = "UTC+05:45"
        rule = g.Rule("rule-k", "*", D(2026, 12, 5), label,
                      "synthetic rule boundary", "Verified",
                      "age", "completed_years", 2, D.min)
        for padding, raw_size, inner_size, outer_size in (
                (64357, 64838, 65485, 65535),
                (64358, 64839, 65486, 65536),
                (64359, 64840, 65487, 65537)):
            with self.subTest(outer_size=outer_size):
                birth = g.Fact("birth-k", "fixture-k", D(2026, 12, 6), label,
                               "synthetic boundary-" + "x" * padding, "Observed",
                               "birth_date", D(2004, 4, 7), D.min)
                raw = wire.canonical(wire.encode((rule, birth)))
                scope = dict(digest=wire.sha256(raw).hexdigest(), ends=[2],
                             selected=2, entity="fixture-k",
                             valid_utc="2026-04-06T20:30:00+00:00",
                             known_through="2026-12-06",
                             clock=dict(version="offset-345",
                                        switch_utc="2026-04-01T00:00:00+00:00",
                                        before=345, after=345),
                             tz=label, calendar="gregorian", leap="mar1", budget=10)
                authority = dict(mode=fixed.MODE, scope=scope)
                self.assertEqual((len(raw), len(wire.canonical(authority))),
                                 (raw_size, 406))
                self.assertLessEqual(len(raw), wire.MAX)
                inner = wire.derive(raw, scope)
                self.assertEqual(len(inner), inner_size)
                self.assertEqual(wire.check(raw, scope, inner), inner)
                reply = wire.parse(inner)
                self.assertEqual((reply["valid_day"], reply["precision"],
                                  reply["result"]["status"], reply["result"]["value"],
                                  reply["result"]["deps"]),
                                 ("2026-04-07", "day", "VALUE", [22],
                                  ["rule-k", "birth-k"]))
                candidate = wire.canonical(dict(mode=fixed.MODE, reply=reply))
                self.assertEqual(len(candidate), outer_size)
                if outer_size <= wire.MAX:
                    self.assertEqual(fixed.derive(raw, authority), candidate)
                    self.assertEqual(fixed.check(raw, authority, candidate), candidate)
                else:
                    with self.assertRaisesRegex(ValueError, "invalid frame size"):
                        fixed.derive(raw, authority)
                    self.assertIsNone(fixed.check(raw, authority, candidate))

    @staticmethod
    def launch():
        return [sys.executable, "-B", "-E", "-S", "-m",
                "reproduction.gkr_fixed_offset_replay_dev"]

    @unittest.skipUnless(os.name == "posix", "POSIX source descriptor fixture")
    def test_cli_pipe_with_independent_authority(self):
        raw, a = fixture((RULE, OLD, U, NEW), DAYS[-1], K1, "feb28", 4)
        new = fixed.derive(raw, a)
        old = fixed.derive(raw, dict(a, scope=dict(a["scope"], selected=2)))
        bare = wire.derive(raw, a["scope"])
        self.assertLess(len(raw), 4096)
        for payload, expected in ((new, 0), (old, 1), (bare, 1)):
            rd, wr = os.pipe()
            try:
                with os.fdopen(wr, "wb") as send:
                    send.write(raw)
                reply = subprocess.run(
                    self.launch() + [wire.canonical(a).decode("ascii"), str(rd)],
                    input=payload, capture_output=True, pass_fds=(rd,), timeout=15)
                self.assertEqual((reply.returncode, reply.stdout),
                                 (expected, new if expected == 0 else b""))
            finally:
                os.close(rd)


if __name__ == "__main__":
    main()
