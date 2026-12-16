from dataclasses import replace
from datetime import date
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS, Ledger, Record
from reproduction import gkr_age_wire_dev as wire
from reproduction.parent_temporal_commit_dev import BirthAnnotation, reopen
from reproduction.parent_birth_month_commit_dev import BirthMonthFixture, check, derive

K0, K1 = date(2026, 12, 1), date(2026, 12, 2)
BEFORE = "2026-12-19T22:59:59.999999+00:00"
AT = "2026-12-19T23:00:00+00:00"
raw = "parent(a,b)"
ROWS = (Record(raw, "report", 1), Record(raw, "operator", 1, "ADMIT", 1),
        Record(raw, "operator", 1, "RETRACT", 1), Record(raw, "operator", 1, "ADMIT", 1))
ANN = (BirthAnnotation(K0, date.min, "old", "Observed", (2000, 12)),
       BirthAnnotation(K1, None, "notice", "Observed", None),
       BirthAnnotation(K1, date.min, "new", "Observed", (2000, 11)))


def build(path, *, split, owner="case", notes=ANN):
    fixture = BirthMonthFixture(path, owner)
    try:
        if not split:
            return fixture.append(fixture.initial, ROWS, notes), None
        first = fixture.append(fixture.initial, ROWS[:2], notes[:1])
        return fixture.append(first, ROWS[2:], notes[1:]), first
    finally:
        fixture.close()


def dump(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        return tuple(tuple(db.execute(select)) for select in (
            "SELECT * FROM events ORDER BY n", "SELECT * FROM dev_owner",
            "SELECT * FROM dev_annotation ORDER BY n", "SELECT * FROM dev_commit ORDER BY n",
            "SELECT * FROM sqlite_master ORDER BY name",
        ))
    finally:
        db.close()


def result(reply):
    v = wire.parse(reply)["reply"]["reply"]
    return v["valid_day"], v["result"]["value"], v["result"]["deps"]


class BirthMonthCommitTests(TestCase):
    def test_physical_commit_and_knowledge_are_independent(self):
        with TemporaryDirectory() as d:
            whole, split, ordinary = (Path(d)/n for n in ("whole", "split", "ordinary"))
            a, _ = build(whole, split=False)
            b, old_pin = build(split, split=True)
            reference = Ledger(ordinary)
            try:
                self.assertEqual(reference.append(GENESIS, ROWS), a.raw_tip)
                self.assertEqual(reference.read(a.raw_tip, version=2)[2], old_pin.raw_tip)
                expected_raw = tuple(reference.db.execute("SELECT * FROM events ORDER BY n"))
            finally:
                reference.close()
            self.assertEqual(a.raw_tip, b.raw_tip)
            self.assertNotEqual(a.commit_tip, b.commit_tip)
            self.assertEqual(dump(whole)[0], expected_raw)
            self.assertEqual(dump(split)[0], expected_raw)
            before = [(dump(p), p.read_bytes()) for p in (whole, split)]
            self.assertIsNone(derive(whole, a, 2, utc=AT, known=K0))
            self.assertIsNone(derive(split, old_pin, 2, utc=AT, known=K0))
            self.assertIsNone(derive(split, a, 4, utc=AT, known=K0))
            for path, pin in ((whole, a), (split, b)):
                early = derive(path, pin, 4, utc=BEFORE, known=K0)
                self.assertEqual(result(early), ("2026-12-19", [25, 26], ["age-rule", "raw1-admit2"]))
                old_same_instant = derive(path, pin, 4, utc=AT, known=K0)
                self.assertEqual(result(old_same_instant),
                                 ("2026-12-20", [25, 26], ["age-rule", "raw1-admit2"]))
                answer = derive(path, pin, 4, utc=AT, known=K1)
                self.assertEqual(result(answer), ("2026-12-20", [26],
                                                   ["age-rule", "raw1-withdraw3", "raw1-admit4"]))
                self.assertEqual(check(path, pin, 4, answer, utc=AT, known=K1), answer)
                self.assertIsNone(check(path, pin, 4, early, utc=AT, known=K1))
                self.assertIsNone(check(path, pin, 4, old_same_instant, utc=AT, known=K1))
            historical = derive(split, b, 2, utc=AT, known=K1)
            self.assertEqual(result(historical), ("2026-12-20", [25, 26], ["age-rule", "raw1-admit2"]))
            self.assertEqual([(dump(p), p.read_bytes()) for p in (whole, split)], before)

    def test_equal_value_reissue_is_not_old_cut_or_foreign_owner(self):
        with TemporaryDirectory() as d:
            p, q = Path(d)/"mine", Path(d)/"foreign"
            equal = (*ANN[:2], replace(ANN[2], birth_month=ANN[0].birth_month))
            pin, _ = build(p, split=True, notes=equal)
            other, _ = build(q, split=True, notes=equal, owner="other")
            previous = derive(p, pin, 2, utc=AT, known=K1)
            fresh = derive(p, pin, 4, utc=AT, known=K1)
            self.assertEqual(result(previous)[:2], result(fresh)[:2])
            self.assertNotEqual(result(previous)[2], result(fresh)[2])
            self.assertIsNone(check(p, pin, 4, previous, utc=AT, known=K1))
            self.assertIsNone(check(q, other, 4, fresh, utc=AT, known=K1))
            self.assertIsNone(derive(q, pin, 4, utc=AT, known=K1))
            for wrong in ("2026-12-19T23:00:00", "2026-12-19T23:00:00+01:00",
                          "2026-02-30T23:00:00+00:00", "9999-12-31T23:59:59+00:00"):
                self.assertIsNone(derive(p, pin, 4, utc=wrong, known=K1))
                self.assertIsNone(check(p, pin, 4, fresh, utc=wrong, known=K1))

    def test_rollback_leaves_no_partially_visible_typed_rows(self):
        with TemporaryDirectory() as d:
            path = Path(d)/"tx"
            fixture = BirthMonthFixture(path, "case")
            try:
                pin = fixture.append(fixture.initial, ROWS[:2], ANN[:1])
                before = dump(path)
                for point in ("raw", "annotations", "marker"):
                    with self.assertRaises(InterruptedError):
                        fixture.append(pin, ROWS[2:], ANN[1:], interrupt=point)
                    self.assertEqual(dump(path), before)
                    self.assertIsNone(derive(path, pin, 4, utc=AT, known=K1))
                with self.assertRaises(ValueError):
                    fixture.append(pin, ROWS[2:], (ANN[1], replace(ANN[2], birth_month=(True, 12))))
                self.assertEqual(dump(path), before)
            finally:
                fixture.close()

    def test_missing_file_and_changed_tail_cannot_answer_even_at_earlier_cut(self):
        with TemporaryDirectory() as d:
            path = Path(d)/"damaged"
            absent = Path(d)/"absent"
            pin, _ = build(path, split=True)
            good = derive(path, pin, 2, utc=AT, known=K0)
            self.assertIsNotNone(good)
            self.assertIsNone(derive(absent, pin, 2, utc=AT, known=K0))
            self.assertFalse(absent.exists())
            db = sqlite3.connect(path)
            try:
                with db:
                    db.execute("UPDATE dev_annotation SET month=10 WHERE n=4")
            finally:
                db.close()
            snapshot = dump(path), path.read_bytes()
            self.assertIsNone(derive(path, pin, 2, utc=AT, known=K0))
            self.assertIsNone(check(path, pin, 2, good, utc=AT, known=K0))
            self.assertEqual((dump(path), path.read_bytes()), snapshot)

    def test_legacy_reopen_still_propagates_path_and_close_errors(self):
        from logistream.core import gkr
        from tests.test_parent_temporal_commit_dev import build as legacy_build
        with TemporaryDirectory() as d:
            path = Path(d)/"legacy"
            pin, _ = legacy_build(path, False)
            query = gkr.Query("a", "parent_b", date(2026,12,14),
                              date(2026,12,16), gkr.Context("UTC"))
            self.assertIsNotNone(reopen(path, pin, 4, query))
            with self.assertRaises(TypeError):
                reopen(None, pin, 4, query)
            close_original = Ledger.close
            def close_after_read(reader):
                close_original(reader)
                raise ValueError("close boundary")

            with patch.object(Ledger, "close", autospec=True, side_effect=close_after_read) as close:
                with self.assertRaisesRegex(ValueError, "close boundary"):
                    reopen(path, pin, 4, query)
            close.assert_called_once()
