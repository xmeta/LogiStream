"""#99: a retained version must name the exact committed manifest it reads."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import SnapshotStore, admit, raw


class CommittedManifestTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "fixture.sqlite"
        self.prefix = (raw(("a", "b")), admit(("a", "b"), 1))
        self.suffix = (raw(("b", "c")), admit(("b", "c"), 3))
        with closing(SnapshotStore(self.path)) as s:
            self.first = s.append(GENESIS, self.prefix)
            self.old = self._publish(s, "old", self.first)
            self.tip = s.append(self.first, self.suffix)
            self.new = self._publish(s, "new", self.tip)
            self.old_manifest = self._stored(s, self.old)
            self.new_manifest = self._stored(s, self.new)
            for identity, blob in ((self.old, self.old_manifest), (self.new, self.new_manifest)):
                canonical = json.dumps(json.loads(blob), sort_keys=True, separators=(",", ":"))
                self.assertEqual(sha256(canonical.encode()).hexdigest(), identity)
            self.assertEqual(s.answer(self.old, "ancestor(a,c)", self.tip).status, "NOT_IN_SNAPSHOT")
            self.assertEqual(s.answer(self.new, "ancestor(a,c)", self.tip).status, "VERIFIED")

    def _publish(self, store, job, tip):
        self.assertEqual(store.stage(job, tip).status, "STAGED")
        result = store.publish(job, tip)
        self.assertEqual(result.status, "COMMITTED")
        return result.snapshot

    @staticmethod
    def _stored(store, identity):
        return store.db.execute("SELECT manifest FROM snapshots WHERE id=?", (identity,)).fetchone()[0]

    def _fault(self, blob):
        # Simulate corrupt/inconsistent committed metadata in the disposable fixture.
        with closing(SnapshotStore(self.path)) as s, s.db:
            s.db.execute("UPDATE snapshots SET manifest=? WHERE id=?", (blob, self.old))

    def _raw_unchanged(self, s):
        _, seen, actual_tip = s.ledger.read(self.tip)
        self.assertEqual((seen, actual_tip), (self.prefix + self.suffix, self.tip))
        self.assertEqual(s.ledger.read(self.tip, len(self.prefix))[1:], (self.prefix, self.first))

    @staticmethod
    def _pointer_log(store):
        return store.db.execute("SELECT * FROM pointer_log ORDER BY epoch").fetchall()

    def test_pinned_read_never_answers_from_another_committed_manifest(self):
        self._fault(self.new_manifest)
        with closing(SnapshotStore(self.path)) as s:
            with patch.object(s, "_body", side_effect=AssertionError("nonmatching body was read")):
                denied = s.answer(self.old, "ancestor(a,c)", self.tip)
            self.assertEqual((denied.status, denied.snapshot), ("UNKNOWN", self.old))
            self.assertFalse(s.db.in_transaction)
            self.assertEqual(s.current(), (self.new, 2))
            self.assertEqual(s.answer(self.new, "ancestor(a,c)", self.tip).status, "VERIFIED")
            self.assertEqual(self._stored(s, self.old), self.new_manifest)
            self._raw_unchanged(s)

    def test_rollback_refuses_mismatched_target_without_writes(self):
        self._fault(self.new_manifest)
        with closing(SnapshotStore(self.path)) as s:
            log = self._pointer_log(s)
            self.assertEqual(s.rollback(self.new, self.old).status, "REJECTED")
            self.assertEqual(s.current(), (self.new, 2))
            self.assertEqual(self._pointer_log(s), log)
            self.assertEqual(self._stored(s, self.old), self.new_manifest)
            self._raw_unchanged(s)

    def test_rebuild_neither_recreates_another_versions_body_nor_claims_success(self):
        self._fault(self.new_manifest)
        with closing(SnapshotStore(self.path)) as s:
            body = s.bodies / json.loads(self.new_manifest)["body"]
            body.unlink()  # simulate a separately missing file in the disposable store
            paths = {p.name: p.read_bytes() for p in s.bodies.iterdir()}
            log = self._pointer_log(s)
            with patch.object(s, "_replay", side_effect=AssertionError("nonmatching replay was attempted")):
                self.assertEqual(s.rebuild(self.old, self.tip).status, "REJECTED")
            self.assertEqual(s.current(), (self.new, 2))
            self.assertEqual(self._pointer_log(s), log)
            self.assertEqual({p.name: p.read_bytes() for p in s.bodies.iterdir()}, paths)
            self.assertEqual(self._stored(s, self.old), self.new_manifest)
            self._raw_unchanged(s)
            result = s.rebuild(self.new, self.tip)
            self.assertEqual((result.status, result.snapshot), ("COMMITTED", self.new))
            self.assertTrue(body.exists())

    def test_malformed_committed_metadata_fails_closed(self):
        for malformed in ("{", "[]", None, b"{}"):
            with self.subTest(malformed=malformed):
                self._fault(malformed)
                with closing(SnapshotStore(self.path)) as s:
                    self.assertEqual(s.answer(self.old, "ancestor(a,b)", self.tip).status, "UNKNOWN")
                    self.assertEqual(s.rollback(self.new, self.old).status, "REJECTED")
                    self.assertEqual(s.rebuild(self.old, self.tip).status, "REJECTED")
                    self.assertEqual(s.current(), (self.new, 2))
                    self.assertFalse(s.db.in_transaction)

    def test_invalid_text_and_blob_alias_in_a_reopened_store_are_refused(self):
        for kind, payload in (("text", b'["\xff"]'), ("blob", self.old_manifest.encode())):
            with self.subTest(kind=kind):
                with closing(SnapshotStore(self.path)) as s, s.db:
                    if kind == "text":
                        s.db.execute("UPDATE snapshots SET manifest=CAST(? AS TEXT) WHERE id=?",
                                     (payload, self.old))
                    else:
                        s.db.execute("UPDATE snapshots SET manifest=? WHERE id=?", (payload, self.old))
                with closing(SnapshotStore(self.path)) as s:
                    row = s.db.execute(
                        "SELECT typeof(manifest), CAST(manifest AS BLOB) FROM snapshots WHERE id=?",
                        (self.old,)).fetchone()
                    self.assertEqual(row, (kind, payload))
                    log = self._pointer_log(s)
                    self.assertEqual(s.answer(self.old, "ancestor(a,b)", self.tip).status, "UNKNOWN")
                    self.assertEqual(s.rollback(self.new, self.old).status, "REJECTED")
                    self.assertEqual(s.rebuild(self.old, self.tip).status, "REJECTED")
                    self.assertEqual(s.current(), (self.new, 2))
                    self.assertEqual(self._pointer_log(s), log)
                    self.assertFalse(s.db.in_transaction)
                    self._raw_unchanged(s)

    def test_valid_utf16_legacy_stores_remain_readable_and_rebuildable(self):
        for encoding in ("UTF-16le", "UTF-16be"):
            with self.subTest(encoding=encoding):
                path = self.path.with_name(encoding + ".sqlite")
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute(f"PRAGMA encoding='{encoding}'")
                    db.execute("CREATE TABLE encoding_fixture (value TEXT)")
                with closing(SnapshotStore(path)) as s:
                    self.assertEqual(s.db.execute("PRAGMA encoding").fetchone()[0], encoding)
                    first = s.append(GENESIS, self.prefix)
                    old = self._publish(s, "旧版🙂", first)
                    tip = s.append(first, self.suffix)
                    new = self._publish(s, "new", tip)
                    formatted = json.dumps(json.loads(self._stored(s, old)),
                                           indent=2, ensure_ascii=False)
                    self.assertIn("旧版🙂", formatted)
                    with s.db:
                        s.db.execute("UPDATE snapshots SET manifest=? WHERE id=?", (formatted, old))
                with closing(SnapshotStore(path)) as s:
                    self.assertEqual(s.answer(old, "ancestor(a,b)", tip).status, "VERIFIED")
                    self.assertEqual(s.answer(old, "ancestor(a,c)", tip).status, "NOT_IN_SNAPSHOT")
                    self.assertEqual(s.rollback(new, old).status, "COMMITTED")
                    result = s.rebuild(old, tip)
                    self.assertEqual((result.status, result.snapshot), ("COMMITTED", old))
                    self.assertEqual(s.publish("new", first).detail, "already published")
                    self.assertEqual(s.current(), (old, 3))

    def test_unrelated_sqlite_query_failure_stays_visible(self):
        with closing(SnapshotStore(self.path)) as s:
            with s.db:
                s.db.execute("ALTER TABLE snapshots RENAME TO temporarily_missing")
            with self.assertRaisesRegex(sqlite3.OperationalError, "no such table"):
                s.answer(self.old, "ancestor(a,b)", self.tip)
            with self.assertRaisesRegex(sqlite3.OperationalError, "no such table"):
                s.rollback(self.new, self.old)
            with self.assertRaisesRegex(sqlite3.OperationalError, "no such table"):
                s.rebuild(self.old, self.tip)
            self.assertFalse(s.db.in_transaction)
            self.assertEqual(s.current(), (self.new, 2))
            self._raw_unchanged(s)

    def test_hash_uses_canonical_content_and_historical_publish_receipt_is_unchanged(self):
        self._fault(json.dumps(json.loads(self.old_manifest), indent=2))
        with closing(SnapshotStore(self.path)) as s:
            self.assertEqual(s.current(), (self.new, 2))
            self.assertEqual(s.answer(self.old, "ancestor(a,b)", self.tip).status, "VERIFIED")
            self.assertEqual(s.answer(self.old, "ancestor(a,c)", self.tip).status, "NOT_IN_SNAPSHOT")
            self.assertEqual(s.rollback(self.new, self.old).status, "COMMITTED")
            self.assertEqual(s.rebuild(self.old, self.tip).snapshot, self.old)
            replay = s.publish("new", self.first)
            self.assertEqual((replay.status, replay.detail, replay.snapshot),
                             ("COMMITTED", "already published", self.new))
            self.assertEqual(s.current(), (self.old, 3))
            self._raw_unchanged(s)


if __name__ == "__main__":
    unittest.main()
