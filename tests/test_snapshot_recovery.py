"""#99: one synthetic SQLite store, interrupted writer, retained reader IDs."""
from contextlib import closing
from itertools import product
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from logistream.core.ledger import DOMAIN, GENESIS, solve
from logistream.core.snapshot_txn import SnapshotStore, admit, raw, retract


ROOT = Path(__file__).resolve().parents[1]


def interrupted_writer(path, tip, old, new, point):
    """Observe the uncommitted CAS through a separate connection before exiting."""
    reader = SnapshotStore(path)

    def before_commit():
        if reader.current() != (old, 1):
            raise RuntimeError("uncommitted pointer visible")
        if reader.answer(new, "ancestor(a,d)", tip).detail != "unpublished version":
            raise RuntimeError("uncommitted snapshot visible")
        if point == "before_commit":
            os._exit(9)

    def after_commit():
        if point == "after_commit":
            os._exit(10)

    writer = SnapshotStore(path, {"before_commit": before_commit, "after_commit": after_commit})
    writer.publish("winner", tip)
    raise RuntimeError("interruption hook not reached")


class SnapshotRecoveryTests(unittest.TestCase):
    def check_version(self, store, version, tip, watermark, expected_tip):
        # #35 forward proof search, not snapshot_txn.closure or its replay verifier.
        snap, events, digest = store.ledger.read(tip, watermark)
        self.assertEqual((len(events), digest), (watermark, expected_tip))
        for a, b in product(DOMAIN, repeat=2):
            text = f"ancestor({a},{b})"
            reference = solve(snap, digest, text)
            self.assertIn(reference.status, ("VERIFIED", "NONDERIVED"), text)
            if reference.status == "VERIFIED":
                self.assertTrue(reference.recheck(snap, digest, text), text)
            expected = "VERIFIED" if reference.status == "VERIFIED" else "NOT_IN_SNAPSHOT"
            answer = store.answer(version, text, tip)
            self.assertEqual((answer.status, answer.snapshot), (expected, version), text)

    def test_interrupted_publish_with_reader_and_competing_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.sqlite"
            with closing(SnapshotStore(path)) as writer:
                old_tip = writer.append(GENESIS, [raw(("a", "b")), admit(("a", "b"), 1)])
                old = writer.stage("base", old_tip).snapshot
                self.assertEqual(writer.publish("base", old_tip).status, "COMMITTED")
                mid = writer.append(old_tip, [raw(("b", "c")), admit(("b", "c"), 3)])
                rival = writer.stage("rival", mid).snapshot
                tip = writer.append(mid, [raw(("c", "d")), admit(("c", "d"), 5)])
                new = writer.stage("winner", tip).snapshot
                self.assertTrue(old and rival and new)
                self.assertEqual(len({old, rival, new}), 3)

            with closing(SnapshotStore(path)) as reader:
                pinned = reader.current()
                self.assertEqual(pinned, (old, 1))
                for point, code, expected in (("before_commit", 9, pinned),
                                              ("after_commit", 10, (new, 2))):
                    child = subprocess.run(
                        [sys.executable, "-B", "-c",
                         "import sys; from tests.test_snapshot_recovery import interrupted_writer; "
                         "interrupted_writer(*sys.argv[1:])", str(path), tip, old, new, point],
                        cwd=ROOT, capture_output=True, timeout=30)
                    self.assertEqual(child.returncode, code, child.stderr)
                    self.assertEqual(reader.current(), expected, point)
                    self.check_version(reader, pinned[0], tip, 2, old_tip)
                    if point == "before_commit":
                        self.assertEqual(reader.answer(new, "ancestor(a,d)", tip).status, "UNKNOWN")
                    else:
                        self.check_version(reader, new, tip, 6, tip)

            # All connections closed. A retry must not advance the epoch.
            with closing(SnapshotStore(path)) as resumed:
                self.assertEqual(resumed.current(), (new, 2))
                retry = resumed.publish("winner", tip)
                self.assertEqual((retry.status, retry.snapshot), ("COMMITTED", new))
                conflict = resumed.publish("rival", tip)
                self.assertEqual((conflict.status, conflict.detail),
                                 ("REBASE_REQUIRED", "base version changed"))
                self.assertEqual(resumed.current(), (new, 2))
                self.assertEqual(resumed.answer(rival, "ancestor(a,c)", tip).status, "UNKNOWN")
                self.check_version(resumed, new, tip, 6, tip)
                published_tip = tip
                tip = resumed.append(tip, [retract(("a", "b"), 1)])
                self.assertEqual(resumed.rollback(new, old).status, "COMMITTED")

            with closing(SnapshotStore(path)) as restored:
                self.assertEqual(restored.current(), (old, 3))
                # A delayed receipt is neither a fresh publish nor proof of currentness.
                before = restored.ledger.read(tip)[1:]
                self.assertEqual((len(before[0]), before[1]), (7, tip))
                for retry_tip in (published_tip, tip):
                    receipt = restored.publish("winner", retry_tip)
                    self.assertEqual((receipt.status, receipt.detail, receipt.snapshot),
                                     ("COMMITTED", "already published", new))
                    self.assertEqual(restored.current(), (old, 3))
                    self.assertEqual(restored.ledger.read(tip)[1:], before)
                    self.assertEqual(restored.answer(old, "ancestor(b,d)", tip).status,
                                     "NOT_IN_SNAPSHOT")
                    live = restored.answer(receipt.snapshot, "ancestor(b,d)", tip)
                    self.assertEqual((live.status, live.detail), ("VERIFIED", "3,5"))
                    self.assertEqual(restored.answer(receipt.snapshot, "ancestor(a,d)", tip).status,
                                     "UNKNOWN")
                for version in (old, new):
                    self.assertEqual(restored.answer(version, "ancestor(a,b)", tip).status, "UNKNOWN")
                self.assertEqual(restored.answer(new, "ancestor(a,d)", tip).status, "UNKNOWN")
                self.assertEqual(restored.answer(new, "ancestor(b,d)", tip).status, "VERIFIED")
                conflict = restored.publish("rival", tip)
                self.assertEqual((conflict.status, conflict.detail),
                                 ("REBASE_REQUIRED", "retraction after watermark"))
                self.assertEqual(restored.current(), (old, 3))
