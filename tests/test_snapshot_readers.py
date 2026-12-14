"""#99: real SQLite read transactions, distinct from pinning a version ID."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS, Ledger, solve
from logistream.core.snapshot_txn import SnapshotStore, admit, raw, retract


FIRST = (raw(("a", "b")), admit(("a", "b"), 1))
MORE = (raw(("b", "c")), admit(("b", "c"), 3))


class SnapshotReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "memory.sqlite"

    def initial(self, writer):
        tip = writer.append(GENESIS, FIRST)
        old = writer.stage("seed", tip).snapshot
        self.assertEqual(writer.publish("seed", tip).status, "COMMITTED")
        self.assertEqual(writer.current(), (old, 1))
        return tip, old

    def test_answer_owns_one_read_view_and_releases_it(self):
        with closing(SnapshotStore(self.path)) as writer, closing(SnapshotStore(self.path)) as reader:
            tip, old = self.initial(writer)
            query = "ancestor(a,b)"
            seen = []
            reader.db.set_trace_callback(
                lambda sql: seen.append((sql.lower(), reader.db.in_transaction))
            )
            try:
                self.assertEqual(reader.answer(old, query, tip).status, "VERIFIED")
            finally:
                reader.db.set_trace_callback(None)
            controls = {"begin", "commit", "rollback", "savepoint", "release", "end"}
            self.assertEqual(
                [sql.split()[0] for sql, _ in seen if sql.split()[0] in controls],
                ["begin", "rollback"],
            )
            for table in ("snapshots", "events", "policy"):
                reads = [inside for sql, inside in seen if f" from {table} " in sql]
                self.assertTrue(reads, table)
                self.assertTrue(all(reads), table)
            self.assertFalse(reader.db.in_transaction)

            later_tip = writer.append(tip, MORE)
            self.assertEqual(reader.answer(old, query, tip).status, "UNKNOWN")
            self.assertFalse(reader.db.in_transaction)
            self.assertEqual(reader.answer(old, query, later_tip).status, "VERIFIED")

    def test_answer_releases_owned_view_on_unexpected_error(self):
        with closing(SnapshotStore(self.path)) as writer, closing(SnapshotStore(self.path)) as reader:
            tip, old = self.initial(writer)
            with patch.object(reader.ledger, "_load", side_effect=RuntimeError("synthetic failure")):
                with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
                    reader.answer(old, "ancestor(a,b)", tip)
            self.assertFalse(reader.db.in_transaction)
            self.assertEqual(reader.answer(old, "ancestor(a,b)", tip).status, "VERIFIED")

    def test_current_filter_cannot_use_an_old_transaction(self):
        for change in ("DELETE", "RETRACT"):
            path = self.path.with_name(change + ".db")
            with self.subTest(change=change), closing(SnapshotStore(path)) as writer, \
                    closing(SnapshotStore(path)) as reader:
                tip, old = self.initial(writer)
                query = "ancestor(a,b)"
                self.assertEqual(reader.answer(old, query, tip).status, "VERIFIED")
                reader.db.execute("BEGIN")
                self.assertEqual(reader.current(), (old, 1))  # establish WAL read view
                if change == "DELETE":
                    writer.policy("DELETE", 1)
                else:
                    tip = writer.append(tip, [retract(("a", "b"), 1)])
                self.assertEqual(writer.answer(old, query, tip).status, "UNKNOWN")
                self.assertEqual(reader.answer(old, query, tip).status, "UNKNOWN")
                self.assertTrue(reader.db.in_transaction)
                reader.db.rollback()
                self.assertEqual(reader.answer(old, query, tip).status, "UNKNOWN")

    def test_same_job_contends_while_reader_is_pinned(self):
        entered, release = Event(), Event()

        def hold():
            entered.set()
            if not release.wait(15):
                raise TimeoutError("second publisher did not enter")

        def publish():
            with closing(SnapshotStore(self.path, {"before_commit": hold})) as first:
                return first.publish("next", tip)

        with closing(SnapshotStore(self.path)) as second, closing(SnapshotStore(self.path)) as reader:
            self.assertEqual(reader.db.execute("PRAGMA journal_mode").fetchone(), ("wal",))
            old_tip, old = self.initial(second)
            tip = second.append(old_tip, MORE)
            new = second.stage("next", tip).snapshot
            rival = second.stage("rival", tip).snapshot
            reader.db.execute("BEGIN")
            self.assertEqual(reader.current(), (old, 1))
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(publish)
                try:
                    self.assertTrue(entered.wait(10))
                    self.assertEqual(second.current(), (old, 1))
                    self.assertEqual(second.answer(new, "ancestor(a,c)", tip).status, "UNKNOWN")
                    second.db.execute("PRAGMA busy_timeout=0")
                    with self.assertRaises(sqlite3.OperationalError) as exc:
                        second.publish("next", tip)
                    self.assertEqual(exc.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
                    self.assertFalse(second.db.in_transaction)
                finally:
                    release.set()
                result = future.result(timeout=10)
            self.assertEqual((result.status, result.snapshot), ("COMMITTED", new))
            self.assertEqual(second.current(), (new, 2))
            self.assertEqual(reader.current(), (old, 1))
            self.assertEqual(reader.answer(old, "ancestor(a,b)", tip).status, "UNKNOWN")
            self.assertTrue(reader.db.in_transaction)
            reader.db.rollback()
            self.assertEqual(reader.current(), (new, 2))
            self.assertEqual(reader.answer(old, "ancestor(a,b)", tip).status, "VERIFIED")
            self.assertEqual(reader.answer(old, "ancestor(a,c)", tip).status, "NOT_IN_SNAPSHOT")
            self.assertEqual(reader.answer(new, "ancestor(a,c)", tip).status, "VERIFIED")

        with closing(SnapshotStore(self.path)) as again:
            retry = again.publish("next", tip)
            self.assertEqual((retry.status, retry.snapshot), ("COMMITTED", new))
            self.assertEqual(again.publish("rival", tip).status, "REBASE_REQUIRED")
            self.assertEqual(again.answer(rival, "ancestor(a,c)", tip).status, "UNKNOWN")
            self.assertEqual(again.current(), (new, 2))
            for version, records, digest, expected in (
                (old, FIRST, old_tip, "NONDERIVED"), (new, FIRST + MORE, tip, "VERIFIED")
            ):
                snap, history, actual = again.ledger.read(tip, len(records))
                self.assertEqual((history, actual), (records, digest))
                query = "ancestor(a,c)"
                reference = solve(snap, digest, query)
                self.assertEqual(reference.status, expected)
                status = "NOT_IN_SNAPSHOT" if expected == "NONDERIVED" else expected
                self.assertEqual(again.answer(version, query, tip).status, status)

    def test_ledger_journal_controls(self):
        # Separate temporary #35 ledgers. Never change SnapshotStore's own mode.
        for mode in ("delete", "wal"):
            path = self.path.with_name(mode + "-ledger.db")
            with self.subTest(mode=mode), closing(Ledger(path)) as writer:
                actual = writer.db.execute("PRAGMA journal_mode=" + mode).fetchone()
                self.assertEqual(actual, (mode,))
                tip = writer.append(GENESIS, FIRST)
                writer.db.execute("PRAGMA busy_timeout=0")
                with closing(Ledger(path)) as reader:
                    reader.db.execute("BEGIN")
                    self.assertEqual(reader.read(tip)[1], FIRST)
                    if mode == "delete":
                        with self.assertRaises(sqlite3.OperationalError) as exc:
                            writer.append(tip, MORE)
                        self.assertEqual(exc.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
                        self.assertFalse(writer.db.in_transaction)
                    else:
                        latest = writer.append(tip, MORE)
                    self.assertEqual(reader.read(tip)[1], FIRST)
                    reader.db.rollback()
                    if mode == "delete":
                        self.assertEqual(writer.read(tip)[1], FIRST)
                        latest = writer.append(tip, MORE)
                    self.assertEqual(reader.read(latest)[1], FIRST + MORE)
