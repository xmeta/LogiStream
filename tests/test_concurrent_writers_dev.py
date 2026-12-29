"""#586 (#358 案3): concurrent writers on one SQLite file, development control only."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Event, Thread
import time
import unittest

from logistream.core import snapshot_txn as st
from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import Outcome, SnapshotStore, admit, raw
from reproduction import concurrent_writers_dev as cw

WAIT = 10  # safety bound only; no step below depends on a sleep finishing


class LegacyStore(SnapshotStore):
    """``stage`` as it was at main 1f397be: the body is written before the lock."""

    def stage(self, job, tip, budget=10_000):
        resumed = self._resume_staged(job)
        if resumed is not None:
            return resumed
        base, _ = self.current()
        events, active, digest = self.ledger._load(tip)
        payload = st.closure(active, budget)
        body = st._canon({"operator": st.OPERATOR, "facts": payload}).encode()
        body_digest = st._digest(body)
        raw_ids = sorted({r for _, s in payload for r in s} | set(active))
        manifest = {
            "job": job, "base": base, "watermark": len(events), "raw_tip": digest,
            "policy_watermark": self._policy_seq(), "raw_ids": raw_ids,
            "body": body_digest, "operator": st.OPERATOR, "verifier": self._verifier(),
        }
        manifest["checks"] = {"replay": self._check(manifest, tip, body)}
        self._write_body(body_digest, body)
        snapshot = st._digest(st._canon(manifest).encode())
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            resumed = self._resume_staged(job)
            if resumed is not None:
                return resumed
            self.db.execute("INSERT INTO staged VALUES (?,?,?)", (job, st._canon(manifest), snapshot))
        return Outcome("STAGED", "", snapshot)


class LockProbe(sqlite3.Connection):
    """Announce the second stager's ``BEGIN IMMEDIATE`` before it can block on the lock."""
    trying = None
    first_rows = None

    def execute(self, sql, *args):
        if sql.strip().upper() != "BEGIN IMMEDIATE":
            return super().execute(sql, *args)
        LockProbe.trying.set()
        cursor = super().execute(sql, *args)
        # Inside its own write lock: was the first stager's row already committed?
        LockProbe.first_rows = super().execute(
            "SELECT count(*) FROM staged WHERE job='a'").fetchone()[0]
        return cursor


def probed(store):
    store.ledger.db.close()
    store.ledger.db = store.db = sqlite3.connect(store.path, factory=LockProbe)
    store.db.execute("PRAGMA synchronous=FULL")
    return store


def race(store_class):
    """First stager pauses inside its body write until the second tries the lock."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "memory.sqlite"
        with closing(SnapshotStore(path)) as s:
            tip = s.append(GENESIS, (raw(("a", "b")), admit(("a", "b"), 1)))
        first_in, second_wrote = Event(), Event()
        LockProbe.trying, LockProbe.first_rows = Event(), None
        seen = {}

        def first_hook():
            first_in.set()
            seen["second tried the lock"] = LockProbe.trying.wait(WAIT)

        results, second_ready = {}, Event()

        def stage(name, make, before):
            # Each SQLite connection is created and used in its own thread. A
            # store writes its schema rows on opening, so both open before the
            # first stager takes the lock.
            with closing(make()) as s:
                before()
                try:
                    results[name] = s.stage(name, tip).status
                except Exception as exc:  # recorded, then asserted by the caller
                    results[name] = type(exc).__name__

        def second_before():
            second_ready.set()
            if not first_in.wait(WAIT):
                raise AssertionError("first stager never reached its body write")

        b = Thread(target=stage, args=(
            "b", lambda: probed(store_class(path, {"after_tmp_write": second_wrote.set})),
            second_before))
        a = Thread(target=stage, args=(
            "a", lambda: store_class(path, {"after_tmp_write": first_hook}),
            lambda: second_ready.wait(WAIT)))
        b.start()
        a.start()
        a.join(3 * WAIT)
        b.join(3 * WAIT)
        leftovers = sorted(p.name for p in (path.parent / (path.name + ".bodies")).iterdir())
        published = None
        if results == {"a": "STAGED", "b": "STAGED"}:
            with closing(SnapshotStore(path)) as s:
                published = (s.publish("a", tip).status, s.publish("b", tip).status,
                             s.answer(s.current()[0], "ancestor(a,b)", tip).status)
        return {"results": results, "seen": seen, "second wrote": second_wrote.is_set(),
                "first row seen by second lock": LockProbe.first_rows,
                "leftovers": leftovers, "published": published}


class SameBodyStageTests(unittest.TestCase):
    """Fixed interleaving through explicit synchronisation points, not timing."""

    def test_second_stager_takes_the_lock_only_after_the_first_commits(self):
        out = race(SnapshotStore)
        self.assertEqual(out["results"], {"a": "STAGED", "b": "STAGED"})
        self.assertEqual(out["seen"], {"second tried the lock": True})
        # The second stager's lock returned after the first stager's row was committed,
        # and it found the complete body without writing it again.
        self.assertEqual(out["first row seen by second lock"], 1)
        self.assertFalse(out["second wrote"])
        self.assertEqual(len(out["leftovers"]), 1)
        self.assertFalse(out["leftovers"][0].endswith(".tmp"))
        self.assertEqual(out["published"], ("COMMITTED", "REBASE_REQUIRED", "VERIFIED"))

    def test_same_interleaving_fails_on_the_pre_586_stage(self):
        # Negative control: the old order lets the second stager truncate, rewrite
        # and rename the shared temporary file before it tries the lock.
        out = race(LegacyStore)
        self.assertEqual(out["results"], {"a": "FileNotFoundError", "b": "STAGED"})
        self.assertEqual(out["seen"], {"second tried the lock": True})
        self.assertTrue(out["second wrote"])


class GroupTeardownTests(unittest.TestCase):
    """Abnormal children never leave a live process or a hung trial behind."""

    def test_missing_results_and_blocked_children_are_reaped(self):
        started = time.monotonic()
        with cw.Group(timeout=2) as g:
            out, stop = g.c.Queue(), g.stop()
            barrier = g.barrier(3)
            blocked = [g.start(cw.block_on_barrier, barrier, out) for _ in range(2)]
            crashed = g.start(cw.crash_before_result, out)
            looping = g.start(cw.loop_until_stop, stop, out)
            got = g.collect(out, 4)
        self.assertEqual(got, [])  # nobody reported before the deadline
        self.assertTrue(all(not p.is_alive() for p in g.procs))
        self.assertEqual(crashed.exitcode, 3)
        self.assertEqual(looping.exitcode, 0)  # the stop event ended it
        self.assertTrue(all(p.exitcode == 1 for p in blocked))  # BrokenBarrierError
        self.assertEqual(g.stuck, [])
        self.assertLess(time.monotonic() - started, 30)

    @unittest.skipUnless(os.name == "posix", "SIGTERM can be ignored only on POSIX")
    def test_child_ignoring_terminate_is_killed(self):
        with cw.Group(timeout=1) as g:
            started = g.c.Event()
            p = g.start(cw.ignore_terminate, started)
            self.assertTrue(started.wait(WAIT))
        self.assertFalse(p.is_alive())
        self.assertEqual(g.stuck, [p.pid])
        self.assertEqual(p.exitcode, -9)

    def test_exception_inside_the_group_still_tears_down(self):
        with self.assertRaises(RuntimeError):
            with cw.Group(timeout=2) as g:
                stop, out = g.stop(), g.c.Queue()
                p = g.start(cw.loop_until_stop, stop, out)
                raise RuntimeError("driver failed mid-trial")
        self.assertFalse(p.is_alive())
        self.assertEqual(p.exitcode, 0)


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

    def test_survivors_saw_sqlite_busy_while_the_killer_held_the_lock(self):
        for name, survivors in (("S1c", cw.WRITERS - 1), ("S3k", cw.RECEIVERS - 1)):
            rows = [r for r in self.report if r.scenario == name]
            held = [r.state[3] for r in rows]
            self.assertEqual(held, [survivors] * cw.TRIALS, name)


class KillInjectionTests(unittest.TestCase):
    """The probe and the killer's exit code tell a valid injection from a broken one."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "s3.sqlite")
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            cw.settle.create_schema(db)

    def test_probe_acquires_a_free_lock(self):
        self.assertEqual(cw.probe(self.path), "acquired")

    def test_killer_without_release_exits_with_the_timeout_code(self):
        with cw.Group(timeout=WAIT) as g:
            holding, release, out = g.c.Event(), g.c.Event(), g.c.Queue()
            killer = g.start(cw.s3_receiver, self.path, None, out,
                             kill=(holding, release, 0.5))
            self.assertTrue(holding.wait(WAIT))
            self.assertEqual(cw.probe(self.path), "busy")  # held, uncommitted
            killer.join(WAIT)
        self.assertEqual(killer.exitcode, cw.RELEASE_TIMEOUT_CODE)
        self.assertNotEqual(cw.RELEASE_TIMEOUT_CODE, cw.KILL_CODE)
        self.assertEqual(cw.probe(self.path), "acquired")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(cw.settle.rows(db), (0, 0, 0))

    def test_released_killer_exits_with_the_kill_code(self):
        with cw.Group(timeout=WAIT) as g:
            holding, release, out = g.c.Event(), g.c.Event(), g.c.Queue()
            killer = g.start(cw.s3_receiver, self.path, None, out,
                             kill=(holding, release, WAIT))
            self.assertTrue(holding.wait(WAIT))
            release.set()
            killer.join(WAIT)
        self.assertEqual(killer.exitcode, cw.KILL_CODE)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(cw.settle.rows(db), (0, 0, 0))

if __name__ == "__main__":
    unittest.main()
