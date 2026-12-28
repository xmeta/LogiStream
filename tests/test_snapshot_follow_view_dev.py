"""Synthetic independent-connection read-view diagnostics; not a token API."""
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import SnapshotStore, admit, raw, retract
from reproduction.snapshot_follow_view_dev import (
    ReadView, _SnapshotView, _open_reader, answer_current)


Q = "ancestor(a,c)"


class SnapshotFollowViewTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "synthetic # store.sqlite"
        self.writer = SnapshotStore(self.path)
        self.addCleanup(self.writer.close)
        self.reader = SnapshotStore(self.path)
        self.addCleanup(self.reader.close)
        self.tip = self.writer.append(
            GENESIS, (raw(("a", "b")), admit(("a", "b"), 1),
                      raw(("b", "c")), admit(("b", "c"), 3)))

    def publish(self, job):
        staged = self.writer.stage(job, self.tip)
        self.assertEqual(staged.status, "STAGED")
        committed = self.writer.publish(job, self.tip)
        self.assertEqual(committed.status, "COMMITTED")
        self.assertEqual(committed.snapshot, staged.snapshot)
        return committed.snapshot

    def follow(self, query=Q, principal="public"):
        return answer_current(self.path, query, tip=self.tip, principal=principal)

    def assertUnknown(self, answer):
        self.assertEqual(answer.outcome.status, "UNKNOWN")
        self.assertEqual(answer.outcome.snapshot, "")
        self.assertIsNone(answer.view)
        self.assertFalse(self.reader.db.in_transaction)

    def assertMatches(self, answer, snapshot, query, principal, epoch, policy_seq, expected):
        self.assertEqual(answer.outcome,
                         self.reader.answer(snapshot, query, self.tip, principal=principal))
        self.assertEqual(answer.outcome.status, expected)
        self.assertEqual(answer.view, ReadView(
            self.tip, epoch, snapshot, policy_seq,
            ("ancestor", *query[9:-1].split(",")), principal))
        self.assertFalse(self.reader.db.in_transaction)

    def test_unpublished_then_published_positive_and_snapshot_absence(self):
        self.assertUnknown(self.follow())
        staged = self.writer.stage("a", self.tip)
        self.assertEqual(staged.status, "STAGED")
        self.assertUnknown(self.follow())
        old = self.publish("a")
        yes = self.follow()
        self.assertMatches(yes, old, Q, "public", 1, 0, "VERIFIED")
        self.assertEqual(yes.outcome.detail, "1,3")
        absent = self.follow("ancestor(c,a)")
        self.assertMatches(absent, old, "ancestor(c,a)", "public", 1, 0, "NOT_IN_SNAPSHOT")
        self.assertEqual(absent.outcome.detail, "absent at watermark 4")

    def test_empty_raw_cut_at_genesis_and_policy_watermark(self):
        # A separate store is needed because setUp intentionally has four events.
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "empty.sqlite"
        writer, reader = SnapshotStore(path), SnapshotStore(path)
        self.addCleanup(writer.close)
        self.addCleanup(reader.close)
        writer.policy("ACL", 1, "admin")
        self.assertEqual(writer.stage("empty", GENESIS).status, "STAGED")
        committed = writer.publish("empty", GENESIS)
        self.assertEqual(committed.status, "COMMITTED")
        observed = answer_current(path, Q, tip=GENESIS, principal="public")
        self.assertEqual(observed.outcome, reader.answer(committed.snapshot, Q, GENESIS))
        self.assertEqual(observed.outcome.status, "NOT_IN_SNAPSHOT")
        self.assertEqual(observed.view, ReadView(
            GENESIS, 1, committed.snapshot, 1, ("ancestor", "a", "c"), "public"))
        self.assertFalse(reader.db.in_transaction)

    def test_raw_add_and_correction_require_nonlagging_publication(self):
        old = self.publish("a")
        old_tip = self.tip
        self.assertEqual(self.follow().outcome.status, "VERIFIED")
        self.tip = self.writer.append(
            self.tip, (raw(("c", "d")), admit(("c", "d"), 5)))
        self.assertEqual(self.writer.current(), (old, 1))
        self.assertEqual(self.reader.answer(old, Q, self.tip).status, "VERIFIED")
        for query in (Q, "ancestor(a,d)", "ancestor(d,a)"):
            self.assertUnknown(self.follow(query))
        self.assertUnknown(answer_current(self.path, Q, tip=old_tip, principal="public"))
        newer = self.publish("b")
        self.assertMatches(self.follow("ancestor(a,d)"), newer, "ancestor(a,d)",
                           "public", 2, 0, "VERIFIED")
        self.assertEqual(self.follow("ancestor(a,d)").outcome.detail, "1,3,5")

        self.tip = self.writer.append(self.tip, (retract(("b", "c"), 3),))
        self.assertEqual(self.writer.current(), (newer, 2))
        self.assertEqual(self.reader.answer(newer, Q, self.tip).status, "UNKNOWN")
        for query in (Q, "ancestor(a,b)"):
            self.assertUnknown(self.follow(query))
        latest = self.publish("c")
        self.assertMatches(self.follow(), latest, Q, "public", 3, 0, "NOT_IN_SNAPSHOT")
        self.assertMatches(self.follow("ancestor(a,b)"), latest, "ancestor(a,b)",
                           "public", 3, 0, "VERIFIED")
        self.assertEqual(self.writer.rollback(latest, old).status, "COMMITTED")
        self.assertEqual(self.writer.current(), (old, 4))
        self.assertUnknown(self.follow())

    def test_lagging_candidate_publish_remains_native_but_not_current_raw_view(self):
        staged = self.writer.stage("lagged", self.tip)
        self.assertEqual(staged.status, "STAGED")
        self.tip = self.writer.append(
            self.tip, (raw(("c", "d")), admit(("c", "d"), 5)))
        self.assertEqual(self.writer.publish("lagged", self.tip).status, "COMMITTED")
        self.assertEqual(self.reader.answer(staged.snapshot, Q, self.tip).status, "VERIFIED")
        self.assertEqual(self.reader.answer(staged.snapshot, "ancestor(a,d)", self.tip).status,
                         "NOT_IN_SNAPSHOT")
        self.assertUnknown(self.follow())
        self.assertUnknown(self.follow("ancestor(a,d)"))

    def test_policy_filter_and_aba_and_other_principals(self):
        old = self.publish("a")
        public0 = self.follow()
        self.writer.policy("ACL", 3, "admin")
        self.assertUnknown(self.follow())
        self.assertUnknown(self.follow(principal="other"))
        admin = self.follow(principal="admin")
        self.assertMatches(admin, old, Q, "admin", 1, 1, "VERIFIED")
        self.assertEqual(admin.outcome.detail, "1,3")
        self.assertNotEqual(admin.view, public0.view)
        first_edge = self.follow("ancestor(a,b)")
        self.assertMatches(first_edge, old, "ancestor(a,b)", "public", 1, 1, "VERIFIED")
        self.assertEqual(first_edge.outcome.detail, "1")
        self.writer.policy("ACL", 3, "admin,public")
        public2 = self.follow()
        self.assertMatches(public2, old, Q, "public", 1, 2, "VERIFIED")
        self.assertNotEqual(public2.view, public0.view)
        self.assertUnknown(self.follow(principal="other"))
        self.writer.policy("DELETE", 1)
        self.assertUnknown(self.follow())
        self.assertUnknown(self.follow(principal="admin"))
        self.assertUnknown(self.follow("ancestor(a,b)"))

    def test_rollback_same_snapshot_different_publication_epoch(self):
        old = self.publish("a")
        first = self.follow()
        newer = self.publish("b")
        middle = self.follow()
        self.assertNotEqual(newer, old)
        self.assertMatches(middle, newer, Q, "public", 2, 0, "VERIFIED")
        self.assertEqual(self.writer.rollback(newer, old).status, "COMMITTED")
        back = self.follow()
        self.assertMatches(back, old, Q, "public", 3, 0, "VERIFIED")
        self.assertEqual(back.outcome, first.outcome)
        self.assertNotEqual(back.view, first.view)
        self.assertEqual(first.view.epoch, 1)
        self.assertEqual(back.view.epoch, 3)

    def test_verifier_same_name_reselection_abstains_even_after_republish(self):
        old = self.publish("a")
        self.assertEqual(self.follow().outcome.status, "VERIFIED")
        self.writer.set_verifier("replay-v1")
        self.assertEqual(self.reader.answer(old, Q, self.tip).status, "VERIFIED")
        self.assertUnknown(self.follow())
        self.publish("b")
        self.assertUnknown(self.follow())

    def test_different_verifier_and_name_restoration_abstain(self):
        old = self.publish("a")
        self.writer.set_verifier("replay-v2")
        self.assertUnknown(self.follow())
        self.writer.set_verifier("replay-v1")
        self.assertUnknown(self.follow())
        self.assertEqual(self.reader.answer(old, Q, self.tip).status, "VERIFIED")

    def test_invalid_tip_bad_input_corrupt_body_and_rebuild(self):
        snapshot = self.publish("a")
        for tip in (None, b"f"*64, "Z"*64, "f"*63, GENESIS):
            with self.subTest(tip=tip):
                self.assertUnknown(answer_current(self.path, Q, tip=tip, principal="public"))
        self.assertUnknown(self.follow(principal=None))
        self.assertUnknown(self.follow("parent(a,c)"))
        manifest, _ = self.writer._committed_manifest(snapshot)
        body = self.writer.bodies / manifest["body"]
        body.write_bytes(b"corrupt")
        self.assertUnknown(self.follow())
        self.assertEqual(self.writer.rebuild(snapshot, self.tip).status, "COMMITTED")
        self.assertMatches(self.follow(), snapshot, Q, "public", 1, 0, "VERIFIED")

    def test_caller_owns_active_transaction(self):
        old = self.publish("a")
        committed = self.follow()
        self.reader.db.execute("BEGIN")
        try:
            self.reader.db.execute("INSERT INTO policy(kind,raw,value) VALUES('ACL',3,'admin')")
            # The dedicated reader sees committed state only, not the caller's
            # pending write. The caller's transaction remains exactly as is.
            self.assertEqual(self.follow(), committed)
            self.assertTrue(self.reader.db.in_transaction)
            self.assertEqual(self.reader._policy_seq(), 1)
            self.assertEqual(self.writer._policy_seq(), 0)
            self.assertEqual(self.writer.current(), (old, 1))
        finally:
            self.reader.db.rollback()
        self.assertMatches(self.follow(), old, Q, "public", 1, 0, "VERIFIED")

    def test_unconsumed_caller_cursor_does_not_preserve_stale_policy_in_fresh_view(self):
        old = self.publish("a")
        before = self.follow()
        # Two externally owned connections (reader and writer) plus the
        # adapter's transient independent connection at each call.
        cursor = self.reader.db.execute("SELECT n FROM events ORDER BY n")
        try:
            self.assertEqual(cursor.fetchone(), (1,))
            # The implicit SELECT may still pin WAL despite in_transaction.
            self.assertFalse(self.reader.db.in_transaction)
            self.writer.policy("ACL", 3, "admin")
            self.assertEqual(self.writer._policy_seq(), 1)
            self.assertUnknown(self.follow())
            fresh_admin = self.follow(principal="admin")
            self.assertEqual(fresh_admin.outcome.status, "VERIFIED")
            self.assertEqual(fresh_admin.outcome.detail, "1,3")
            self.assertEqual(fresh_admin.view, ReadView(
                self.tip, 1, old, 1, ("ancestor", "a", "c"), "admin"))
            self.assertNotEqual(fresh_admin.view, before.view)
            # The legacy caller cursor was neither closed nor advanced.
            self.assertEqual(cursor.fetchall(), [(2,), (3,), (4,)])
        finally:
            cursor.close()
        self.assertFalse(self.reader.db.in_transaction)
        self.assertEqual(self.reader._policy_seq(), 1)

    def test_read_only_factory_owns_connection_and_preserves_paths(self):
        old = self.publish("a")
        missing = self.path.with_name("missing # store.sqlite")
        self.assertFalse(missing.exists())
        self.assertUnknown(answer_current(missing, Q, tip=self.tip, principal="public"))
        self.assertFalse(missing.exists())
        self.assertFalse(missing.with_name(missing.name + ".bodies").exists())
        self.assertUnknown(answer_current(self.reader.db, Q, tip=self.tip, principal="public"))
        with _open_reader(self.path) as view:
            db = view.db
            self.assertIsNot(db, self.reader.db)
            self.assertIsNot(db, self.writer.db)
            self.assertFalse(db.in_transaction)
            self.assertEqual(view.bodies, self.writer.bodies)
            self.assertEqual(view.current(), (old, 1))
            # A write attempt in this synthetic fixture must be denied.
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("INSERT INTO verifier(version) VALUES('not-allowed')")
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute("SELECT 1")
        self.assertEqual(self.writer._verifier(), "replay-v1")
        self.assertMatches(self.follow(), old, Q, "public", 1, 0, "VERIFIED")

    def test_read_only_open_failure_does_not_fallback(self):
        self.publish("a")
        options = {"uri": True, "isolation_level": None}
        if hasattr(sqlite3, "LEGACY_TRANSACTION_CONTROL"):
            options["autocommit"] = sqlite3.LEGACY_TRANSACTION_CONTROL
        with patch("reproduction.snapshot_follow_view_dev.sqlite3.connect",
                   side_effect=sqlite3.OperationalError("read-only WAL unavailable")) as connect:
            self.assertUnknown(self.follow())
        connect.assert_called_once_with(self.path.absolute().as_uri() + "?mode=ro", **options)

    def test_wal_pointer_read_pins_raw_policy_and_publication_until_return(self):
        old = self.publish("a")
        old_tip = self.tip
        current = _SnapshotView.current
        updates = []

        def pin_then_commit(view):
            self.assertIsNot(view.db, self.reader.db)
            self.assertIsNot(view.db, self.writer.db)
            pinned = current(view)
            self.assertTrue(view.db.in_transaction)
            self.assertEqual(pinned, (old, 1))
            self.tip = self.writer.append(
                self.tip, (raw(("c", "d")), admit(("c", "d"), 5)))
            self.writer.policy("ACL", 3, "admin")
            updates.append(self.publish("b"))
            self.assertEqual(self.writer.current(), (updates[0], 2))
            self.assertEqual(self.writer._policy_seq(), 1)
            return pinned

        with patch.object(_SnapshotView, "current", autospec=True, side_effect=pin_then_commit):
            as_of = answer_current(self.path, Q, tip=old_tip, principal="public")

        self.assertEqual(len(updates), 1)
        self.assertEqual(as_of.outcome.status, "VERIFIED")
        self.assertEqual(as_of.outcome.detail, "1,3")
        self.assertEqual(as_of.view, ReadView(
            old_tip, 1, old, 0, ("ancestor", "a", "c"), "public"))
        self.assertFalse(self.reader.db.in_transaction)
        self.assertUnknown(answer_current(self.path, Q, tip=old_tip, principal="public"))
        self.assertUnknown(self.follow())  # latest raw is visible, support is not
        latest = self.follow(principal="admin")
        self.assertMatches(latest, updates[0], Q, "admin", 2, 1, "VERIFIED")
        self.assertNotEqual(latest.view, as_of.view)
