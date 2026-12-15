"""#99: identical rebuilt bytes do not authenticate a historical raw prefix."""
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from logistream.core.ledger import GENESIS, Ledger, solve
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

    def test_intact_body_requires_the_published_prefix_on_read(self):
        original = (raw(("a", "b")), admit(("a", "b"), 1))
        suffix = (raw(("d", "e")), admit(("d", "e"), 3))
        query = "ancestor(a,b)"
        for label, history, expected in (
                ("extension", original + suffix, "VERIFIED"),
                ("different source", (replace(original[0], source="other"), original[1]), "VERIFIED"),
                ("different fact", (raw(("d", "e")), admit(("d", "e"), 1)), "NONDERIVED"),
                ("short prefix", original[:1], "NONDERIVED"),
                ("empty", (), "NONDERIVED")):
            with self.subTest(label=label), TemporaryDirectory() as folder:
                path = Path(folder) / "retained.sqlite"
                with closing(SnapshotStore(path)) as store:
                    pin = store.append(GENESIS, original)
                    old = store.stage("retained", pin).snapshot
                    self.assertEqual(store.publish("retained", pin), Outcome("COMMITTED", "", old))
                    if label == "extension":
                        tip = store.append(pin, suffix)
                    else:
                        # Simulate mixed recovery on a disposable DB, not a normal append.
                        # Keep the committed manifest, body and pointer intact.
                        with store.db:
                            store.db.execute("DELETE FROM events")
                        tip = store.append(GENESIS, history) if history else GENESIS

                with closing(SnapshotStore(path)) as reader:
                    state, events, digest = reader.ledger.read(tip)
                    self.assertEqual((events, digest), (history, tip))
                    reference = solve(state, tip, query)
                    self.assertEqual(reference.status, expected)
                    if expected == "VERIFIED":
                        self.assertTrue(reference.recheck(state, tip, query))
                    present = reader.answer(old, query, tip)
                    absent = reader.answer(old, "ancestor(d,e)", tip)
                    if label == "extension":
                        self.assertEqual(present, Outcome("VERIFIED", "1", old))
                        self.assertEqual(absent.status, "NOT_IN_SNAPSHOT")
                    else:
                        refused = Outcome("UNKNOWN", "raw history does not extend snapshot", old)
                        self.assertEqual(present, refused)
                        self.assertEqual(absent, refused)
                    self.assertEqual(reader.ledger.read(tip), (state, history, tip))
                    self.assertEqual(reader.current(), (old, 1))
                    self.assertFalse(reader.db.in_transaction)

    def test_empty_snapshot_is_a_prefix_of_later_history(self):
        with TemporaryDirectory() as folder, closing(SnapshotStore(Path(folder) / "empty.sqlite")) as store:
            empty = store.stage("empty", GENESIS).snapshot
            self.assertEqual(store.publish("empty", GENESIS), Outcome("COMMITTED", "", empty))
            tip = store.append(GENESIS, (raw(("a", "b")), admit(("a", "b"), 1)))
            for current in (GENESIS, tip):
                # A stale tip still fails even when the watermark is zero.
                expected = "UNKNOWN" if current == GENESIS else "NOT_IN_SNAPSHOT"
                self.assertEqual(store.answer(empty, "ancestor(a,b)", current).status, expected)
