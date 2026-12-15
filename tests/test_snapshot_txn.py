"""#99 fault-injection tests for transactional consolidation snapshots."""
import errno
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import (
    CANDIDATE_LIMIT, Outcome, SnapshotStore, admit, closure, raw, retract)

ROOT = Path(__file__).resolve().parents[1]
PUBLISH_POINTS = ("after_begin", "after_checks", "after_snapshot_insert", "before_commit")


class Crash(Exception):
    pass


def crash():
    raise Crash()


class SnapshotTxnTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "memory.sqlite"
        self.open()
        tip = self.store.append(GENESIS, [raw(("a", "b")), admit(("a", "b"), 1),
                                          raw(("b", "c")), admit(("b", "c"), 3)])
        self.tip = tip

    def open(self, hooks=None):
        self.store = SnapshotStore(self.file, hooks)
        self.addCleanup(self.store.close)
        return self.store

    def reopen(self, hooks=None):
        self.store.close()
        return self.open(hooks)

    def stage_publish(self, job):
        staged = self.store.stage(job, self.tip)
        self.assertEqual(staged.status, "STAGED", staged)
        result = self.store.publish(job, self.tip)
        self.assertEqual(result.status, "COMMITTED", result)
        return result.snapshot

    def visible_complete(self):
        """The current pointer names '' or a published snapshot whose body is intact."""
        current, _ = self.store.current()
        if current:
            row = self.store.db.execute("SELECT manifest FROM snapshots WHERE id=?", (current,)).fetchone()
            self.assertIsNotNone(row)
            self.assertIsNotNone(self.store._body(json.loads(row[0])["body"]))
        return current

    def raw_count(self):
        return self.store.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def test_candidate_body_reads_only_limit_plus_one(self):
        for data, named, limit, accepted in (
            (b"{}", b"{}", CANDIDATE_LIMIT, True),
            (b" [] ", b" [] ", 4, True),
            (b" [] \n", b" [] \n", 4, False),
            (b" [] \n", b" [] ", 4, False),
            (b" [] ", b"null", 4, False),
            (b"opaque", b"opaque", 6, True),
        ):
            digest = sha256(named).hexdigest()
            with self.subTest(data=data, named=named, limit=limit), BytesIO(data) as file:
                with patch("logistream.core.snapshot_txn.CANDIDATE_LIMIT", limit), patch.object(
                    Path, "open", autospec=True, return_value=file
                ) as opened, patch.object(file, "read", wraps=file.read) as read:
                    self.assertEqual(self.store._body(digest), data if accepted else None)
                    opened.assert_called_once_with(self.store.bodies / digest, "rb")
                    read.assert_called_once_with(limit + 1)

    def test_candidate_body_io_error_keeps_existing_status_precedence(self):
        old = self.stage_publish("old")
        self.assertEqual(self.store.stage("pending", self.tip).status, "STAGED")
        query = "ancestor(a,c)"
        for error in (FileNotFoundError, PermissionError):
            with self.subTest(error=error), patch.object(Path, "open", side_effect=error):
                self.assertEqual(self.store.publish("old", GENESIS),
                                 Outcome("COMMITTED", "already published", old))
                self.assertEqual(self.store.publish("pending", GENESIS),
                                 Outcome("REJECTED", "candidate body missing or corrupt"))
                self.assertEqual(self.store.answer(old, query, GENESIS),
                                 Outcome("UNKNOWN", "corrupt derived body; rebuild from raw", old))
                self.assertEqual(self.store.current(), (old, 1))
        self.assertEqual(self.store.publish("pending", GENESIS),
                         Outcome("REBASE_REQUIRED", "raw tip moved; re-pin and recheck"))
        self.assertEqual(self.store.answer(old, query, GENESIS),
                         Outcome("UNKNOWN",
                                 "raw tip or history unavailable; retry on a fresh reader", old))

    def test_publish_and_answer(self):
        snap = self.stage_publish("j1")
        self.assertEqual(self.store.current(), (snap, 1))
        self.assertEqual(self.store.answer(snap, "ancestor(a,c)", self.tip).status, "VERIFIED")
        self.assertEqual(self.store.answer(snap, "ancestor(c,a)", self.tip).status, "NOT_IN_SNAPSHOT")
        self.assertEqual(self.store.answer("", "ancestor(a,c)", self.tip).status, "UNKNOWN")

    def test_crash_at_each_publish_point_shows_old_or_new_only(self):
        old = self.stage_publish("j0")
        self.tip = self.store.append(self.tip, [raw(("c", "d")), admit(("c", "d"), 5)])
        for point in PUBLISH_POINTS:
            store = self.reopen({point: crash})
            self.assertEqual(store.stage("j1", self.tip).status, "STAGED")
            before = self.raw_count()
            with self.assertRaises(Crash):
                store.publish("j1", self.tip)
            store = self.reopen()
            self.assertEqual(self.visible_complete(), old, point)
            self.assertEqual(self.raw_count(), before)
            self.assertEqual(store.answer(old, "ancestor(a,d)", self.tip).status, "NOT_IN_SNAPSHOT")
        store = self.reopen({"after_commit": crash})
        with self.assertRaises(Crash):
            store.publish("j1", self.tip)
        store = self.reopen()
        new = self.visible_complete()
        self.assertNotEqual(new, old)
        self.assertEqual(store.answer(new, "ancestor(a,d)", self.tip).status, "VERIFIED")
        # resume is idempotent
        self.assertEqual(store.publish("j1", self.tip).detail, "already published")
        self.assertEqual(store.current()[0], new)

    def test_process_kill_mid_publish(self):
        old = self.stage_publish("j0")
        self.tip = self.store.append(self.tip, [raw(("c", "d")), admit(("c", "d"), 5)])
        self.assertEqual(self.store.stage("j1", self.tip).status, "STAGED")
        self.store.close()
        for point in PUBLISH_POINTS:
            code = (
                "import os, sys\n"
                "from logistream.core.snapshot_txn import SnapshotStore\n"
                f"s = SnapshotStore(sys.argv[1], {{{point!r}: lambda: os._exit(9)}})\n"
                "s.publish('j1', sys.argv[2])\n"
                "os._exit(0)\n")
            proc = subprocess.run([sys.executable, "-c", code, str(self.file), self.tip],
                                  cwd=ROOT, capture_output=True, timeout=60)
            self.assertEqual(proc.returncode, 9, proc.stderr)
            self.open()
            self.assertEqual(self.visible_complete(), old, point)
            self.store.close()
        self.open()
        self.assertEqual(self.store.publish("j1", self.tip).status, "COMMITTED")
        self.assertNotEqual(self.visible_complete(), old)

    def test_torn_or_corrupt_candidate_rejected_and_rebuilt(self):
        store = self.reopen({"after_tmp_write": crash})
        with self.assertRaises(Crash):
            store.stage("j1", self.tip)
        store = self.reopen()
        self.assertIsNone(store.db.execute("SELECT 1 FROM staged").fetchone())
        self.assertEqual(store.stage("j1", self.tip).status, "STAGED")
        manifest = json.loads(store.db.execute("SELECT manifest FROM staged").fetchone()[0])
        body = store.bodies / manifest["body"]
        good = body.read_bytes()
        body.write_bytes(good[:-3])
        self.assertEqual(store.publish("j1", self.tip).detail, "candidate body missing or corrupt")
        self.assertEqual(store.current(), ("", 0))
        body.write_bytes(good)
        snap = store.publish("j1", self.tip).snapshot
        body.write_bytes(b"garbage")
        self.assertEqual(store.answer(snap, "ancestor(a,c)", self.tip).status, "UNKNOWN")
        self.assertEqual(store.rebuild(snap, self.tip).status, "COMMITTED")
        self.assertEqual(store.answer(snap, "ancestor(a,c)", self.tip).status, "VERIFIED")

    def test_manifest_tamper_rejected(self):
        self.store.stage("j1", self.tip)
        manifest = json.loads(self.store.db.execute("SELECT manifest FROM staged").fetchone()[0])
        manifest["raw_ids"] = []
        with self.store.db:
            self.store.db.execute("UPDATE staged SET manifest=?", (json.dumps(manifest),))
        self.assertEqual(self.store.publish("j1", self.tip).detail, "manifest tampered")

    def test_disk_full_leaves_state_unchanged(self):
        def full():
            raise OSError(errno.ENOSPC, "No space left on device")
        old = self.stage_publish("j0")
        store = self.reopen({"after_tmp_write": full})
        self.tip = store.append(self.tip, [raw(("c", "d")), admit(("c", "d"), 5)])
        with self.assertRaises(OSError):
            store.stage("j1", self.tip)
        store = self.reopen()
        self.assertEqual(self.visible_complete(), old)
        self.assertEqual(store.publish("j1", self.tip).status, "REJECTED")
        self.assertEqual(store.stage("j1", self.tip).status, "STAGED")

    def test_duplicate_jobs_and_base_conflict(self):
        self.assertEqual(self.store.stage("j1", self.tip).status, "STAGED")
        self.assertEqual(self.store.stage("j1", self.tip).detail, "resumed")
        self.assertEqual(self.store.stage("j2", self.tip).status, "STAGED")
        self.assertEqual(self.store.publish("j1", self.tip).status, "COMMITTED")
        # j2 was built on the empty base; the pointer moved, so it must rebase.
        self.assertEqual(self.store.publish("j2", self.tip).status, "REBASE_REQUIRED")

    def test_long_reader_keeps_pinned_version(self):
        old = self.stage_publish("j0")
        reader = SnapshotStore(self.file)
        self.addCleanup(reader.close)
        pinned, _ = reader.current()
        self.tip = self.store.append(self.tip, [raw(("c", "d")), admit(("c", "d"), 5)])
        new = self.stage_publish("j1")
        self.assertEqual(pinned, old)
        self.assertEqual(reader.answer(pinned, "ancestor(a,d)", self.tip).status, "NOT_IN_SNAPSHOT")
        self.assertEqual(reader.answer(new, "ancestor(a,d)", self.tip).status, "VERIFIED")

    def test_retraction_after_watermark_and_no_resurrection_on_rollback(self):
        old = self.stage_publish("j0")
        self.store.stage("j1", self.tip)
        self.tip = self.store.append(self.tip, [retract(("b", "c"), 3)])
        self.assertEqual(self.store.publish("j1", self.tip).status, "REBASE_REQUIRED")
        # the retraction also filters the already published snapshot
        self.assertEqual(self.store.answer(old, "ancestor(a,c)", self.tip).status, "UNKNOWN")
        self.assertEqual(self.store.answer(old, "ancestor(a,b)", self.tip).status, "VERIFIED")
        new = self.stage_publish("j2")
        self.assertEqual(self.store.answer(new, "ancestor(a,c)", self.tip).status, "NOT_IN_SNAPSHOT")
        before = self.raw_count()
        self.assertEqual(self.store.rollback(new, old).status, "COMMITTED")
        self.assertEqual(self.store.current()[0], old)
        self.assertEqual(self.raw_count(), before)
        self.assertEqual(self.store.answer(old, "ancestor(a,c)", self.tip).status, "UNKNOWN")
        self.assertEqual(self.store.rollback(new, old).status, "REBASE_REQUIRED")
        self.assertEqual(self.store.rollback(old, "f" * 64).status, "REJECTED")

    def test_policy_changes(self):
        old = self.stage_publish("j0")
        self.store.stage("j1", self.tip)
        self.store.policy("ACL", 3, "admin")
        self.assertEqual(self.store.publish("j1", self.tip).status, "REBASE_REQUIRED")
        self.assertEqual(self.store.answer(old, "ancestor(a,c)", self.tip).status, "UNKNOWN")
        self.assertEqual(self.store.answer(old, "ancestor(a,c)", self.tip, "admin").status, "VERIFIED")
        self.store.policy("DELETE", 1)
        self.assertEqual(self.store.answer(old, "ancestor(a,b)", self.tip, "admin").status, "UNKNOWN")
        with self.assertRaises(ValueError):
            self.store.policy("GRANT", 1)

    def test_verifier_swap_and_revision_after_validation(self):
        self.store.stage("j1", self.tip)
        self.store.set_verifier("replay-v2")
        self.assertEqual(self.store.publish("j1", self.tip).detail, "verifier changed; revalidate")
        self.store.stage("j2", self.tip)
        # a new admitted raw record after validation keeps the candidate publishable
        # (it only lags), but it cannot claim facts it never saw
        self.tip = self.store.append(self.tip, [raw(("c", "d")), admit(("c", "d"), 5)])
        snap = self.store.publish("j2", self.tip).snapshot
        self.assertEqual(self.store.answer(snap, "ancestor(a,d)", self.tip).status, "NOT_IN_SNAPSHOT")

    def test_stale_raw_tip_at_publish(self):
        self.store.stage("j1", self.tip)
        stale = self.tip
        self.tip = self.store.append(self.tip, [retract(("b", "c"), 3)])
        self.assertEqual(self.store.publish("j1", stale).status, "REBASE_REQUIRED")
        self.assertEqual(self.store.current(), ("", 0))

    def test_budget_exhaustion_keeps_current(self):
        old = self.stage_publish("j0")
        self.assertEqual(self.store.stage("j1", self.tip, budget=1).status, "UNKNOWN")
        self.assertEqual(self.store.publish("j1", self.tip).status, "REJECTED")
        self.assertEqual(self.store.current()[0], old)

    def test_independent_replay_matches(self):
        snap = self.stage_publish("j0")
        manifest = json.loads(self.store.db.execute(
            "SELECT manifest FROM snapshots WHERE id=?", (snap,)).fetchone()[0])
        self.store.close()
        ledger = Ledger(self.file)
        self.addCleanup(ledger.close)
        _, active, digest = ledger._load(self.tip, manifest["watermark"])
        self.assertEqual(digest, manifest["raw_tip"])
        body = (self.file.with_name(self.file.name + ".bodies") / manifest["body"]).read_bytes()
        self.assertEqual(json.loads(body)["facts"], closure(active, 1 << 30))
        self.open()


if __name__ == "__main__":
    unittest.main()
