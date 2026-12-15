"""#99: a shared body does not give an unpublished version a commit."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import Outcome, SnapshotStore, admit, raw, retract


class RetainedBodyRecovery(unittest.TestCase):
    def test_interrupted_rebuild_cannot_publish_a_staged_alias(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "memory.sqlite"
        a, b = ("a", "b"), ("c", "d")
        prefix = (raw(a), admit(a, 1))
        suffix = (retract(a, 1), raw(b), admit(b, 4))
        query = "ancestor(c,d)"
        with closing(SnapshotStore(path)) as s:
            first = s.append(GENESIS, prefix)
            old = s.stage("old", first).snapshot
            alias = s.stage("alias", first).snapshot
            self.assertEqual(s.publish("old", first), Outcome("COMMITTED", "", old))
            tip = s.append(first, suffix)
            new = s.stage("new", tip).snapshot
            self.assertEqual(s.publish("new", tip), Outcome("COMMITTED", "", new))
            self.assertEqual(len({old, alias, new}), 3)
            rows = s.db.execute("SELECT job, manifest FROM staged")
            bodies = {job: s.bodies / json.loads(manifest)["body"] for job, manifest in rows}
            target = bodies["old"]
            self.assertEqual(target, bodies["alias"])
            original, other = target.read_bytes(), bodies["new"].read_bytes()
            self.assertEqual(sha256(original).hexdigest(), target.name)
            self.assertEqual(sha256(other).hexdigest(), bodies["new"].name)
            self.assertEqual(len(original), len(other))
            self.assertNotEqual(original, other)

        def check_visibility(store):
            self.assertEqual(store.current(), (new, 2))
            self.assertEqual(store.db.execute(
                "SELECT current FROM pointer_log ORDER BY epoch").fetchall(), [(old,), (new,)])
            self.assertEqual(store.db.execute(
                "SELECT id FROM snapshots ORDER BY epoch").fetchall(), [(old,), (new,)])
            self.assertEqual(store.ledger.read(tip)[1:], (prefix + suffix, tip))
            self.assertEqual(store.answer(new, query, tip), Outcome("VERIFIED", "4", new))
            self.assertEqual(store.answer(alias, query, tip),
                             Outcome("UNKNOWN", "unpublished version"))

        def interrupt():
            raise InterruptedError("interrupted rebuild")

        # A valid but misplaced payload would falsely verify the later claim at the old pin.
        target.write_bytes(other)
        denied = Outcome("UNKNOWN", "corrupt derived body; rebuild from raw", old)
        with closing(SnapshotStore(path, {"after_tmp_write": interrupt})) as s:
            self.assertEqual(s.publish("old", first),
                             Outcome("COMMITTED", "already published", old))
            self.assertEqual(s.answer(old, query, tip), denied)
            self.assertEqual(s.rebuild(alias, tip).status, "REJECTED")
            check_visibility(s)
            with self.assertRaisesRegex(InterruptedError, "interrupted rebuild"):
                s.rebuild(old, tip)

        with closing(SnapshotStore(path)) as s:
            check_visibility(s)
            self.assertEqual(target.read_bytes(), other)
            self.assertEqual(s.answer(old, query, tip), denied)

            # Even an exact temporary copy is not authority to bypass the current
            # ledger tip. A retry receipt for the old job did not confer it either.
            self.assertEqual(target.with_suffix(".tmp").read_bytes(), original)
            with self.assertRaisesRegex(ValueError, "^unexpected tip$"):
                s.rebuild(old, first)
            self.assertEqual(target.read_bytes(), other)
            self.assertEqual(s.answer(old, query, tip), denied)
            check_visibility(s)

            with patch.object(s, "_replay", wraps=s._replay) as replay:
                self.assertEqual(s.rebuild(old, tip), Outcome("COMMITTED", "rebuilt", old))
                replay.assert_called_once_with(tip, len(prefix))

        with closing(SnapshotStore(path)) as s:
            check_visibility(s)
            self.assertEqual(target.read_bytes(), original)
            self.assertEqual(s.answer(old, query, tip),
                             Outcome("NOT_IN_SNAPSHOT", "absent at watermark 2", old))
            self.assertEqual(s.answer(old, "ancestor(a,b)", tip),
                             Outcome("UNKNOWN", "support withdrawn or not visible", old))
