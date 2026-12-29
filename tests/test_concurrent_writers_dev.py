"""#586 (#358 案3): concurrent writers on one SQLite file, development control only."""
from contextlib import closing
from pathlib import Path
import tempfile
from threading import Event, Thread
import unittest

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import SnapshotStore, admit, raw
from reproduction import concurrent_writers_dev as cw


class SameBodyStageTests(unittest.TestCase):
    """Fixed interleaving: two stagers build the same content-addressed body."""

    def test_second_stager_waits_for_the_first_body_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.sqlite"
            with closing(SnapshotStore(path)) as s:
                tip = s.append(GENESIS, (raw(("a", "b")), admit(("a", "b"), 1)))
            first_in, second_wrote = Event(), Event()
            overlapped = []

            def first_hook():
                first_in.set()
                # Before #586 the second stager truncated and rewrote the same
                # temporary file here, and one rename then removed the other's file.
                overlapped.append(second_wrote.wait(1.0))

            results = {}

            def stage(name, hooks):
                with closing(SnapshotStore(path, hooks)) as s:
                    try:
                        results[name] = s.stage(name, tip).status
                    except Exception as exc:  # recorded, then asserted below
                        results[name] = type(exc).__name__

            a = Thread(target=stage, args=("a", {"after_tmp_write": first_hook}))
            a.start()
            self.assertTrue(first_in.wait(10))
            b = Thread(target=stage, args=("b", {"after_tmp_write": second_wrote.set}))
            b.start()
            a.join(10)
            b.join(10)
            self.assertEqual(results, {"a": "STAGED", "b": "STAGED"})
            self.assertEqual(overlapped, [False])
            # The second stager found the complete body and did not write it again.
            self.assertFalse(second_wrote.is_set())
            with closing(SnapshotStore(path)) as s:
                self.assertEqual(s.publish("a", tip).status, "COMMITTED")
                self.assertEqual(s.publish("b", tip).status, "REBASE_REQUIRED")
                snapshot, epoch = s.current()
                self.assertEqual((epoch, s.answer(snapshot, "ancestor(a,b)", tip).status),
                                 (1, "VERIFIED"))
            self.assertEqual([p.name.endswith(".tmp") for p in (path.parent / (
                path.name + ".bodies")).iterdir()], [False])


class ConcurrentWriterTrials(unittest.TestCase):
    """The conditions fixed in Issue #586: six scenarios, 20 trials each."""

    @classmethod
    def setUpClass(cls):
        cls.report = cw.run()

    def test_fixed_parameters(self):
        self.assertEqual((cw.TRIALS, cw.WRITERS, cw.BATCHES, cw.BATCH, cw.RETRIES,
                          cw.READERS, cw.RECEIVERS), (20, 6, 5, 2, 200, 2, 8))

    def test_no_violation_in_any_trial(self):
        self.assertEqual(len(self.report), 6 * cw.TRIALS)
        self.assertEqual([r for r in self.report if r.problems], [], cw.summary(self.report))

    def test_contention_happened(self):
        stale = sum(r.state[1] for r in self.report if r.scenario == "S1b")
        self.assertGreater(stale, 0, "no stale-tip refusal: the writers never raced")


if __name__ == "__main__":
    unittest.main()
