"""#99: identical rebuilt bytes do not authenticate a historical raw prefix."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import Outcome, SnapshotStore, admit, raw


class SnapshotRawPrefixRecovery(unittest.TestCase):
    def test_current_tip_and_matching_body_do_not_replace_the_historical_prefix(self):
        original = (raw(("a", "b")), admit(("a", "b"), 1),
                    raw(("b", "c")), admit(("b", "c"), 3))
        query = "ancestor(a,b)"
        for changed in (0, 2):  # A source label before or after the old watermark.
            with self.subTest(changed_record=changed + 1), TemporaryDirectory() as folder:
                path = Path(folder) / "committed.sqlite"
                store = SnapshotStore(path)
                alternate = Ledger(":memory:")
                try:
                    old_tip = store.append(GENESIS, original[:2])
                    staged = store.stage("retained", old_tip)
                    published = store.publish("retained", old_tip)
                    self.assertEqual(published, Outcome("COMMITTED", "", staged.snapshot))
                    old = published.snapshot
                    tip = store.append(old_tip, original[2:])
                    manifest = json.loads(store.db.execute(
                        "SELECT manifest FROM snapshots WHERE id=?", (old,)).fetchone()[0])
                    self.assertEqual((manifest["watermark"], manifest["raw_tip"]), (2, old_tip))
                    body = store.bodies / manifest["body"]
                    intact = body.read_bytes()
                    self.assertEqual(json.loads(intact)["facts"], [[["ancestor", "a", "b"], [1]]])

                    revised = list(original)
                    revised[changed] = replace(revised[changed], source="other-source")
                    other_tip = alternate.append(GENESIS, revised)
                    self.assertNotEqual(other_tip, tip)
                    other, _, _ = alternate.read(other_tip)
                    prefix, _, prefix_tip = alternate.read(other_tip, 2)
                    self.assertEqual(other.identity, store.ledger.read(tip)[0].identity)
                    self.assertEqual(prefix.identity, store.ledger.read(tip, 2)[0].identity)
                    self.assertEqual(alternate._load(other_tip, 2)[1], {1: ("parent", "a", "b")})
                    self.assertEqual(prefix_tip == old_tip, changed == 2)

                    # Fault injection on disposable state: the other raw log
                    # is internally valid, but the committed manifest is unchanged.
                    rows = alternate.db.execute("SELECT * FROM events ORDER BY n").fetchall()
                    with store.db:
                        store.db.execute("DELETE FROM events")
                        store.db.executemany("INSERT INTO events VALUES (?,?,?)", rows)
                    broken = b"corrupt derived body"
                    body.write_bytes(broken)
                finally:
                    alternate.close()
                    store.close()

                recovered = SnapshotStore(path)
                try:
                    self.assertEqual(recovered.current(), (old, 1))
                    pinned = recovered.ledger.read(other_tip)
                    self.assertEqual(pinned, (other, tuple(revised), other_tip))
                    outcome = recovered.rebuild(old, other_tip)
                    if changed == 0:
                        self.assertEqual(outcome, Outcome(
                            "REJECTED", "raw history does not reproduce snapshot"))
                        self.assertEqual(body.read_bytes(), broken)
                        self.assertEqual(recovered.answer(old, query, other_tip), Outcome(
                            "UNKNOWN", "corrupt derived body; rebuild from raw", old))
                    else:
                        self.assertEqual(outcome, Outcome("COMMITTED", "rebuilt", old))
                        self.assertEqual(body.read_bytes(), intact)
                        self.assertEqual(recovered.answer(old, query, other_tip),
                                         Outcome("VERIFIED", "1", old))
                    self.assertEqual(recovered.ledger.read(other_tip), pinned)
                    self.assertEqual(recovered.current(), (old, 1))
                    self.assertEqual(recovered.db.execute(
                        "SELECT id, manifest, epoch FROM snapshots").fetchall(),
                        [(old, json.dumps(manifest, sort_keys=True, separators=(",", ":")), 1)])
                finally:
                    recovered.close()
