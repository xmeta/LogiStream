"""Fixed serial callback boundaries; existing #411 crash suite remains separate."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from reproduction.receiver_journal_dev import CatchupSnapshotHandoff, ReceiverJournal
from tests.test_receiver_journal_dev import GENESIS, OWNER, ROWS, TIP, SnapshotStore, journal_rows

PHASES = ("reserved", "before_receive", "verified_in_ram", "inside_commit", "committed")


class StopHere(Exception):
    pass


class PublicationScopeTests(TestCase):
    def test_stop_and_continue_at_each_real_publication_boundary(self):
        for phase in PHASES:
            for change in ("steady", "new", "aba"):
                for abort in (False, True):
                    for deliver in (False, True):
                        with self.subTest(phase=phase, change=change, abort=abort, deliver=deliver):
                            self.case(phase, change, abort, deliver)

    def case(self, phase, change, abort, deliver):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "receiver.sqlite"
            source = SnapshotStore(root / "source.sqlite")
            self.assertEqual(source.append(GENESIS, ROWS), TIP)
            self.assertEqual(source.stage("first", TIP).status, "STAGED")
            self.assertEqual(source.publish("first", TIP).status, "COMMITTED")
            first = source.current()
            receiver = ReceiverJournal(path, source, TIP, OWNER, mode="initialize")
            history = source.ledger.read(TIP)[1]
            calls, receives, visited = [], [], []
            call_original, receive_original = CatchupSnapshotHandoff.call, CatchupSnapshotHandoff.receive

            def native_call(native, key):
                calls.append(native.versions())
                return call_original(native, key)

            def native_receive(native, key, reply):
                receives.append(native.versions())
                return receive_original(native, key, reply)

            def stop(here):
                if here != phase:
                    return
                visited.append(here)
                # A separate reader cannot observe the tentative UPDATE.
                if here == "inside_commit":
                    self.assertEqual(journal_rows(root), [("old", None, None, 4, 0)])
                if change != "steady":
                    self.assertEqual(source.stage("next", TIP).status, "STAGED")
                    self.assertEqual(source.publish("next", TIP).status, "COMMITTED")
                    second = source.current()
                    self.assertNotEqual(second[0], first[0])
                    if change == "aba":
                        self.assertEqual(source.rollback(second[0], first[0]).status, "COMMITTED")
                        self.assertEqual(source.current()[0], first[0])
                    self.assertNotEqual(source.current()[1], first[1])
                    self.assertEqual(source.ledger.read(TIP)[1], history)
                    for pointer in (first[0], source.current()[0]):
                        checked = source.answer(pointer, "ancestor(a,b)", TIP, principal="public")
                        self.assertEqual((checked.status, checked.detail), ("VERIFIED", "1"))
                if abort:
                    raise StopHere()

            with patch.object(CatchupSnapshotHandoff, "call", native_call), patch.object(
                    CatchupSnapshotHandoff, "receive", native_receive):
                if abort:
                    with self.assertRaises(StopHere):
                        receiver.attempt("old", stop=stop, deliver=deliver)
                else:
                    stable_result = "PROJECTED" if deliver else "RETIRED"
                    expected_return = (stable_result if change == "steady" else
                                       "HELD" if phase == "reserved" else "UNBOUND")
                    self.assertEqual(receiver.attempt("old", stop=stop, deliver=deliver), expected_return)
                self.assertEqual(visited, [phase])
                want_call = int(phase != "reserved" or (not abort and change == "steady"))
                want_receive = int(phase not in ("reserved", "before_receive")
                                   or (not abort and (phase != "reserved" or change == "steady")))
                self.assertEqual((len(calls), len(receives)), (want_call, want_receive))
                if phase == "committed" or (not abort and change == "steady"):
                    persisted = ("PROJECTED", 2, 4, 1) if deliver else ("RETIRED", 2, 4, 0)
                elif abort or phase == "reserved":
                    persisted = (None, None, 4, 0)
                else:
                    persisted = ("RETIRED", 2, 4, 0)
                self.assertEqual(journal_rows(root), [("old", *persisted)])
                if change != "steady":
                    expected_observe = ("UNBOUND", None, 4 if persisted[0] is None else 0, 0)
                    expected_retry = "UNBOUND"
                elif persisted[0] is None:
                    expected_observe, expected_retry = ("HELD", None, 4, 0), "DUPLICATE"
                else:
                    expected_observe = (persisted[0], 2, 0, persisted[3])
                    expected_retry = "DUPLICATE"
                self.assertEqual(receiver.observe("old"), expected_observe)
                self.assertEqual(receiver.attempt("old"), expected_retry)
                if change != "steady":
                    before_fresh = journal_rows(root)
                    self.assertEqual(receiver.attempt("fresh", deliver=deliver), "UNBOUND")
                    self.assertEqual(receiver.observe("fresh"), ("ABSENT", None, 0, 0))
                    self.assertEqual(journal_rows(root), before_fresh)
                self.assertEqual((len(calls), len(receives)), (want_call, want_receive))
            receiver.close()
            source.close()
            source = SnapshotStore(root / "source.sqlite")
            image = path.read_bytes()
            try:
                if change == "steady":
                    receiver = ReceiverJournal(path, source, TIP, OWNER, mode="resume")
                    try:
                        self.assertEqual(receiver.observe("old"), expected_observe)
                    finally:
                        receiver.close()
                else:
                    with self.assertRaisesRegex(ValueError, "trusted scope"):
                        ReceiverJournal(path, source, TIP, OWNER, mode="resume")
                self.assertEqual(journal_rows(root), [("old", *persisted)])
                self.assertEqual(path.read_bytes(), image)
            finally:
                source.close()
