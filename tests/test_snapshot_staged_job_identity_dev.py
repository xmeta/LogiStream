"""Fixed synthetic recovery checks for staging job identity (#99)."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import Outcome, SnapshotStore, admit, raw


class StagedJobIdentityTests(TestCase):
    def fixture(self, encoding="UTF-8"):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "fixed.sqlite"
        with sqlite3.connect(path) as db:
            db.execute(f"PRAGMA encoding='{encoding}'")
            db.execute("CREATE TABLE synthetic_encoding_marker (k INTEGER)")
            self.assertEqual(db.execute("PRAGMA encoding").fetchone(), (encoding,))
        db.close()
        s = SnapshotStore(path)
        self.addCleanup(s.close)
        tip = s.append(GENESIS, [raw(("a", "b")), admit(("a", "b"), 1)])
        history = s.stage("history", tip)
        self.assertEqual(s.publish("history", tip).snapshot, history.snapshot)
        return path, s, tip, history.snapshot

    @staticmethod
    def stage_row(s, job):
        return s.db.execute("SELECT manifest,snapshot FROM staged WHERE job=?", (job,)).fetchone()

    @staticmethod
    def state(s, tip):
        return (s.ledger.read(tip), s.current(),
                s.db.execute("SELECT * FROM pointer_log ORDER BY epoch").fetchall(),
                s.db.execute("SELECT * FROM snapshots ORDER BY id").fetchall(),
                s.db.execute("SELECT job,CAST(manifest AS BLOB),CAST(snapshot AS BLOB) FROM staged ORDER BY job").fetchall())

    def test_real_row_swap_or_committed_substitution_is_rejected_after_reopen(self):
        for destination in ("second", "history"):
            with self.subTest(destination=destination):
                path, s, tip, history = self.fixture()
                first = s.stage("first", tip)
                second = s.stage("second", tip)
                self.assertNotEqual(first.snapshot, second.snapshot)
                a, b = self.stage_row(s, "first"), self.stage_row(s, "second")
                ma, mb = json.loads(a[0]), json.loads(b[0])
                self.assertEqual((ma.pop("job"), mb.pop("job")), ("first", "second"))
                self.assertEqual(ma, mb)
                target = self.stage_row(s, destination)
                native_state = self.state(s, tip)
                s.close()
                with sqlite3.connect(path) as db:
                    db.execute("UPDATE staged SET manifest=?,snapshot=? WHERE job='first'", target)
                    if destination == "second":
                        db.execute("UPDATE staged SET manifest=?,snapshot=? WHERE job='second'", a)
                db.close()
                s = SnapshotStore(path)
                self.addCleanup(s.close)
                before = self.state(s, tip)
                self.assertEqual(before[:4], native_state[:4])
                for job in ("first", "second") if destination == "second" else ("first",):
                    deny = Outcome("REJECTED", "staged manifest belongs to another job")
                    self.assertEqual(s.stage(job, tip), deny)
                    self.assertEqual(s.publish(job, tip), deny)
                self.assertEqual(s.stage("history", tip), Outcome("STAGED", "resumed", history))
                self.assertEqual(s.publish("history", tip),
                                 Outcome("COMMITTED", "already published", history))
                self.assertEqual(self.state(s, tip), before)

    def test_stage_rechecks_late_existing_record_inside_transaction(self):
        path, s, tip, history = self.fixture()
        second = s.stage("second", tip)
        genuine = self.stage_row(s, "second")
        check = s._check

        # The last step before stage takes the writer lock. Since #586 the
        # body file is written under that lock, so it is no longer the gap.
        def stage_elsewhere(manifest, tip, body):
            result = check(manifest, tip, body)
            with sqlite3.connect(path) as other:
                other.execute("INSERT INTO staged VALUES (?,?,?)", ("first", *genuine))
            other.close()
            return result

        prior = self.state(s, tip)
        with patch.object(s, "_check", side_effect=stage_elsewhere):
            self.assertEqual(s.stage("first", tip),
                             Outcome("REJECTED", "staged manifest belongs to another job"))
        self.assertEqual(self.state(s, tip)[:4], prior[:4])
        self.assertEqual(self.stage_row(s, "first"), genuine)
        self.assertEqual(s.stage("second", tip), Outcome("STAGED", "resumed", second.snapshot))
        self.assertEqual(s.publish("history", tip),
                         Outcome("COMMITTED", "already published", history))

    def test_valid_json_whitespace_and_utf16_are_accepted(self):
        for encoding in ("UTF-8", "UTF-16le", "UTF-16be"):
            with self.subTest(encoding=encoding):
                _, s, tip, history = self.fixture(encoding)
                staged = s.stage("正規", tip)
                m, _ = self.stage_row(s, "正規")
                alternate = json.dumps(json.loads(m), ensure_ascii=False, indent=2)
                self.assertNotEqual(alternate, m)
                with s.db:
                    s.db.execute("UPDATE staged SET manifest=? WHERE job='正規'", (alternate,))
                self.assertEqual(s.stage("正規", tip), Outcome("STAGED", "resumed", staged.snapshot))
                self.assertEqual(s.publish("正規", tip), Outcome("COMMITTED", "", staged.snapshot))
                self.assertEqual(s.publish("history", tip),
                                 Outcome("COMMITTED", "already published", history))

    def test_local_corrupt_metadata_is_rejected_but_sqlite_errors_propagate(self):
        _, s, tip, _ = self.fixture()
        for sql in ("manifest=NULL", "snapshot=NULL", "manifest=CAST(x'ff' AS TEXT)",
                    "snapshot=CAST(x'ff' AS TEXT)", "manifest='{'", "manifest='[]'",
                    "snapshot='different-digest'"):
            with self.subTest(sql=sql):
                job = "bad"
                with s.db:
                    s.db.execute("DELETE FROM staged WHERE job=?", (job,))
                self.assertEqual(s.stage(job, tip).status, "STAGED")
                with s.db:
                    s.db.execute("UPDATE staged SET " + sql + " WHERE job=?", (job,))
                before = self.state(s, tip)[:4]
                deny = Outcome("REJECTED", "manifest tampered")
                self.assertEqual(s.stage(job, tip), deny)
                self.assertEqual(s.publish(job, tip), deny)
                self.assertEqual(self.state(s, tip)[:4], before)
        with s.db:
            s.db.execute("DROP TABLE staged")
        for action in (s.stage, s.publish):
            with self.assertRaises(sqlite3.OperationalError):
                action("bad", tip)
