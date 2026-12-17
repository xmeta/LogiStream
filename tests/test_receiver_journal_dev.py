from hashlib import sha256
import json
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS, encode
from logistream.core.snapshot_txn import SnapshotStore, admit, raw
from reproduction.receiver_journal_dev import CatchupSnapshotHandoff, ReceiverJournal

ROWS = (raw(("a", "b"), t=7), admit(("a", "b"), 1, t=9))
OWNER = "one-live-generation"
TIP = GENESIS
for row in ROWS:
    TIP = encode(TIP, row)[1]


def durable_source(store):
    _, rows, tip = store.ledger.read(TIP)
    assert tuple(rows) == ROWS and tip == TIP
    ptr = store.current()
    assert store.answer(ptr[0], "ancestor(a,b)", TIP, principal="public").status == "VERIFIED"
    sql = sha256("\n".join(store.db.iterdump()).encode()).hexdigest()
    bodies = sorted((p.name, sha256(p.read_bytes()).hexdigest())
                    for p in store.bodies.iterdir())
    return ptr, sql, bodies


def journal_rows(root):
    # Separate observation connection: count only the committed rows.
    db = sqlite3.connect((root / "receiver.sqlite").as_uri() + "?mode=ro", uri=True)
    try:
        return db.execute("SELECT request, disposition, spent, allowance, handed "
                          "FROM journal ORDER BY request").fetchall()
    finally:
        db.close()


def child(where, root):

    p = Path(root)
    source = SnapshotStore(p / "source.sqlite")
    receiver = ReceiverJournal(p / "receiver.sqlite", source, TIP, OWNER, mode="resume")
    if where == "reopen":
        state = receiver.observe("old")
        old_retry = receiver.attempt("old")
        new = receiver.attempt("fresh")
        duplicate_fresh = receiver.attempt("fresh")
        for path, tip, owner in ((p / "source.sqlite", TIP, OWNER),
                                 (p / "receiver.sqlite", TIP, "alien"),
                                 (p / "receiver.sqlite", GENESIS, OWNER)):
            try:
                ReceiverJournal(path, source, tip, owner, mode="resume")
            except ValueError:
                pass
            else:
                raise AssertionError("different trusted scope or source alias was accepted")
        calls, reservation_totals = [], []
        call = CatchupSnapshotHandoff.call

        def counted(instance, key):
            calls.append("native call")
            return call(instance, key)

        def on_reserve(phase):
            if phase == "reserved":
                rows = journal_rows(p)
                reservation_totals.append(sum(spent if spent is not None else cap
                                              for _, _, spent, cap, _ in rows))

        with patch.object(CatchupSnapshotHandoff, "call", counted):
            next_result = receiver.attempt("next", stop=on_reserve)
            next_seen = receiver.observe("next")
            too_far = receiver.attempt("too-far", stop=on_reserve)
            far_seen = receiver.observe("too-far")

        msg = (state, old_retry, new, duplicate_fresh, receiver.observe("fresh"),
               next_result, next_seen, too_far, far_seen, calls, reservation_totals,
               journal_rows(p), durable_source(source))
        print(json.dumps(msg), flush=True)
    elif where == "recount":
        before = journal_rows(p)
        with patch.object(CatchupSnapshotHandoff, "call", side_effect=AssertionError("replayed native call")):
            receipts = [receiver.attempt(x) for x in ("old", "fresh", "next", "too-far")]
        print(json.dumps((receipts, before, journal_rows(p), durable_source(source))), flush=True)
    else:
        def stop(phase):
            if phase == where:
                # Bypass finally/close so SQLite recovery, not caller cleanup,
                # decides whether uncommitted writes survive.
                print(json.dumps(phase), flush=True)
                os._exit(0)
        result = receiver.attempt("old", stop=stop, deliver=where != "retired")
        print(json.dumps(result), flush=True)
    receiver.close()
    source.close()


class JournalRestart(unittest.TestCase):
    def test_each_cut_and_scope(self):
        for phase, old in (
                ("reserved", ["HELD", None, 4, 0]),
                ("before_receive", ["HELD", None, 4, 0]),
                ("verified_in_ram", ["HELD", None, 4, 0]),
                ("inside_commit", ["HELD", None, 4, 0]),
                ("committed", ["PROJECTED", 2, 0, 1]),
                ("retired", ["RETIRED", 2, 0, 0])):
            with self.subTest(phase=phase), TemporaryDirectory() as root:
                store = SnapshotStore(Path(root) / "source.sqlite")
                self.assertEqual(store.append(GENESIS, ROWS), TIP)
                self.assertEqual(store.stage("snapshot", TIP).status, "STAGED")
                self.assertEqual(store.publish("snapshot", TIP).status, "COMMITTED")
                baseline = json.loads(json.dumps(durable_source(store)))
                ReceiverJournal(Path(root) / 'receiver.sqlite', store, TIP, OWNER,
                                mode='initialize').close()
                store.close()

                def run(where):
                    p = subprocess.run([sys.executable, "-B", "-E", "-S", "-m",
                                        "tests.test_receiver_journal_dev", where, root],
                                       capture_output=True, text=True, timeout=10)
                    self.assertEqual(p.returncode, 0, p.stderr)
                    return json.loads(p.stdout)
                self.assertEqual(run(phase), phase if phase != "retired" else "RETIRED")
                out = run("reopen")
                projected, absent = ["PROJECTED", 2, 0, 1], ["ABSENT", None, 0, 0]
                rows = [["fresh", "PROJECTED", 2, 4, 1]]
                if old[0] == "HELD":
                    rows.append(["old", None, None, 4, 0])
                    boundary = ["HELD", absent, "HELD", absent, [], []]
                else:
                    rows.extend([["next", "PROJECTED", 2, 4, 1],
                                 ["old", old[0], 2, 4, old[3]]])
                    boundary = ["PROJECTED", projected, "HELD", absent, ["native call"], [8]]
                self.assertEqual(out, [old, "DUPLICATE", "PROJECTED", "DUPLICATE",
                                       projected, *boundary, rows, baseline])
                again = ["DUPLICATE", "DUPLICATE",
                         "HELD" if old[0] == "HELD" else "DUPLICATE", "HELD"]
                self.assertEqual(run("recount"), [again, rows, rows, baseline])

    def test_explicit_init_and_resume_without_old_path_changes(self):
        with TemporaryDirectory() as area:
            p = Path(area)
            source = SnapshotStore(p / "source.sqlite")
            self.assertEqual(source.append(GENESIS, ROWS), TIP)
            self.assertEqual(source.stage("snapshot", TIP).status, "STAGED")
            self.assertEqual(source.publish("snapshot", TIP).status, "COMMITTED")
            baseline = durable_source(source)
            keep = p / "keep.sqlite"
            with self.assertRaises(ValueError):
                ReceiverJournal(keep, source, TIP, OWNER, mode="resume")
            self.assertFalse(keep.exists())
            journal = ReceiverJournal(keep, source, TIP, OWNER, mode="initialize")
            self.assertEqual(journal.attempt("same"), "PROJECTED")
            journal.close()
            old_image = keep.read_bytes()
            with self.assertRaises(FileExistsError):
                ReceiverJournal(keep, source, TIP, OWNER, mode="initialize")
            self.assertEqual(keep.read_bytes(), old_image)
            again = ReceiverJournal(keep, source, TIP, OWNER, mode="resume")
            self.assertEqual(again.observe("same"), ("PROJECTED", 2, 0, 1))
            self.assertEqual(again.attempt("same"), "DUPLICATE")
            again.close()
            never = p / "never.sqlite"
            empty = p / "empty.sqlite"
            with empty.open("xb"):
                pass
            for other in (never, empty):
                with self.assertRaises(ValueError):
                    ReceiverJournal(other, source, TIP, OWNER, mode="resume")
            with self.assertRaises(FileExistsError):
                ReceiverJournal(empty, source, TIP, OWNER, mode="initialize")
            partial = p / "partial.sqlite"
            with sqlite3.connect(partial) as conn:
                conn.execute("CREATE TABLE unrelated (k INTEGER)")
            image = partial.read_bytes()
            with self.assertRaises(ValueError):
                ReceiverJournal(partial, source, TIP, OWNER, mode="resume")
            self.assertEqual(partial.read_bytes(), image)
            self.assertFalse(never.exists())
            self.assertEqual(empty.read_bytes(), b"")
            self.assertEqual(durable_source(source), baseline)
            source.close()

    def test_empty_journal_preserves_full_lifecycle_scope(self):
        for initial_mode in ("initialize", "resume"):
            for change in ("none", "publish", "rollback"):
                with self.subTest(initial_mode=initial_mode, change=change), TemporaryDirectory() as area:
                    root = Path(area)
                    source = SnapshotStore(root / "source.sqlite")
                    path = root / "receiver.sqlite"
                    self.assertEqual(source.append(GENESIS, ROWS), TIP)
                    self.assertEqual(source.stage("first", TIP).status, "STAGED")
                    self.assertEqual(source.publish("first", TIP).status, "COMMITTED")
                    old = source.current()
                    receiver = ReceiverJournal(path, source, TIP, OWNER, mode="initialize")
                    if initial_mode == "resume":
                        receiver.close()
                        receiver = ReceiverJournal(path, source, TIP, OWNER, mode="resume")
                    lifecycle = receiver.db.execute("SELECT * FROM lifecycle").fetchall()
                    self.assertEqual(journal_rows(root), [])
                    if change != "none":
                        self.assertEqual(source.stage("second", TIP).status, "STAGED")
                        self.assertEqual(source.publish("second", TIP).status, "COMMITTED")
                        updated = source.current()
                        self.assertNotEqual(updated[0], old[0])
                        if change == "rollback":
                            self.assertEqual(source.rollback(updated[0], old[0]).status, "COMMITTED")
                            self.assertEqual(source.current()[0], old[0])
                        self.assertNotEqual(source.current()[1], old[1])
                    baseline = durable_source(source)
                    if change == "none":
                        self.assertEqual(receiver.attempt("first"), "PROJECTED")
                    else:
                        with patch.object(CatchupSnapshotHandoff, "call",
                                          side_effect=AssertionError("native call on stale scope")) as call:
                            self.assertEqual(receiver.attempt("first"), "UNBOUND")
                            call.assert_not_called()
                        self.assertEqual(receiver.observe("first"), ("ABSENT", None, 0, 0))
                        self.assertEqual(journal_rows(root), [])
                    self.assertEqual(receiver.db.execute("SELECT * FROM lifecycle").fetchall(), lifecycle)
                    self.assertEqual(durable_source(source), baseline)
                    receiver.close()
                    source.close()
                    source = SnapshotStore(root / "source.sqlite")
                    if change == "none":
                        receiver = ReceiverJournal(path, source, TIP, OWNER, mode="resume")
                        self.assertEqual(receiver.observe("first"), ("PROJECTED", 2, 0, 1))
                        self.assertEqual(receiver.attempt("first"), "DUPLICATE")
                        receiver.close()
                    else:
                        with self.assertRaisesRegex(ValueError, "trusted scope"):
                            ReceiverJournal(path, source, TIP, OWNER, mode="resume")
                        self.assertEqual(journal_rows(root), [])
                    self.assertEqual(durable_source(source), baseline)
                    source.close()


if __name__ == "__main__":
    if len(sys.argv) == 3:
        child(*sys.argv[1:])
    else:
        unittest.main()
