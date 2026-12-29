"""#586 (#358 案3): several OS processes write one SQLite file at the same time.

Development control only. The systems under test are unchanged existing parts:

* S1  ``Ledger.append`` (#35): raw appends, a tip compare-and-swap inside
  ``BEGIN IMMEDIATE``.
* S2  ``SnapshotStore.stage``/``publish`` (#99): candidate bodies and the
  current-pointer compare-and-swap, with concurrent readers.
* S3  ``receive`` of the #411 settlement fixture on a WAL file instead of
  ``:memory:``.

Processes are started with ``multiprocessing`` spawn and released together by
a barrier. The OS scheduler is not seeded, so an interleaving cannot be
replayed; ``Trial`` keeps the trial number, every process result and the final
state. Process death inside a write transaction is injected with ``os._exit``
through a connection subclass owned by the test, not through the parts' API.
That process keeps the lock until every survivor has probed it with a busy
timeout of 0 and seen SQLite's own SQLITE_BUSY; ``Observed`` records how each
survivor's first real ``BEGIN IMMEDIATE`` ended.
``Group`` owns every process of a trial and always tears it down (stop events,
barrier abort, one join deadline, terminate, kill); a missing result is a
violation of that trial, not an exception.

Not covered: power loss, non-POSIX platforms, network file systems, several
stores, rollback or policy changes in parallel, verifier-side state, lock time
or throughput, and any general linearisability claim.
"""
from contextlib import closing
from dataclasses import dataclass
import multiprocessing as mp
import os
from pathlib import Path
from queue import Empty
import sqlite3
from tempfile import TemporaryDirectory
import time

from logistream.core.ledger import GENESIS, Ledger, Record
from logistream.core.snapshot_txn import SnapshotStore, admit, raw
from reproduction import aoe_sqlite_handoff_settlement_dev as settle

# Fixed in Issue #586 before any result was seen.
TRIALS = 20
WRITERS = 6
BATCHES = 5
BATCH = 2
RETRIES = 200
READERS = 2
RECEIVERS = 8
KILL_CODE = 7
RELEASE_TIMEOUT_CODE = 8  # the killer gave up waiting: not a valid injection
JOIN_SECONDS = 120
QUERY = "ancestor(a,b)"
BASE = (raw(("a", "b")), admit(("a", "b"), 1))
MORE = (raw(("b", "c")), admit(("b", "c"), 3))


def ctx():
    return mp.get_context("spawn")


class KillAfter(sqlite3.Connection):
    """Exit the process right after the first statement that starts with ``prefix``.

    The statement has run inside the caller's open write transaction, so the
    process holds the write lock with uncommitted rows. It signals ``holding``
    and exits with ``KILL_CODE`` only once the driver sets ``release``. If the
    release does not come within ``wait`` seconds it exits with
    ``RELEASE_TIMEOUT_CODE`` instead, which the driver counts as a violation.
    """
    prefix = None
    holding = None
    release = None
    wait = JOIN_SECONDS

    def execute(self, sql, *args):
        cursor = super().execute(sql, *args)
        if KillAfter.prefix and sql.lstrip().upper().startswith(KillAfter.prefix):
            KillAfter.holding.set()
            released = KillAfter.release.wait(KillAfter.wait)
            os._exit(KILL_CODE if released else RELEASE_TIMEOUT_CODE)
        return cursor


def arm(prefix, kill):
    KillAfter.prefix = prefix
    KillAfter.holding, KillAfter.release = kill[:2]
    KillAfter.wait = kill[2] if len(kill) > 2 else JOIN_SECONDS


def sqlite_error(exc):
    return "error:%s" % getattr(exc, "sqlite_errorname", type(exc).__name__)


def is_busy(exc):
    return getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY


def probe(path):
    """Try the write lock once without waiting (busy timeout 0).

    ``busy`` is SQLite's own SQLITE_BUSY answer, so somebody held the lock at
    that moment; ``acquired`` means it was free; anything else is reported by
    its SQLite error name.
    """
    with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            return "busy" if is_busy(exc) else sqlite_error(exc)
        db.execute("ROLLBACK")
        return "acquired"


def probe_and_count(path, probes):
    result = probe(path)
    with probes.get_lock():
        probes.value += 1
    return result


class Observed(sqlite3.Connection):
    """How a survivor's first real ``BEGIN IMMEDIATE`` ended.

    ``after-release`` (it returned after the driver released the killer),
    ``busy`` (SQLITE_BUSY after the busy timeout), another SQLite error name,
    or ``before-release``, which would mean that it took the lock while the
    killer still held it. When the statement was issued is not claimed; the
    held lock itself is shown by ``probe``.
    """
    release = None
    waited = None

    def execute(self, sql, *args):
        if Observed.waited is not None or sql.strip().upper() != "BEGIN IMMEDIATE":
            return super().execute(sql, *args)
        try:
            cursor = super().execute(sql, *args)
        except sqlite3.OperationalError as exc:
            Observed.waited = "busy" if is_busy(exc) else sqlite_error(exc)
            raise
        Observed.waited = "after-release" if Observed.release.is_set() else "before-release"
        return cursor


def observe(release):
    Observed.release, Observed.waited = release, None


def record(writer, batch, item):
    # Distinct provenance per record; the fact text itself may repeat.
    return Record("parent(a,b)", "w%d" % writer, batch * BATCH + item)


def latest_tip(path):
    with closing(sqlite3.connect(path, timeout=30)) as db:
        row = db.execute("SELECT digest FROM events ORDER BY n DESC LIMIT 1").fetchone()
    return GENESIS if row is None else row[0]


# --------------------------------------------------------------------- S1
def s1_once(path, writer, barrier, out):
    """S1a: every writer appends one batch against the genesis tip."""
    ledger = Ledger(path)
    barrier.wait()
    try:
        ledger.append(GENESIS, [record(writer, 0, i) for i in range(BATCH)])
        out.put((writer, "OK"))
    except ValueError as exc:
        out.put((writer, "REJECTED:" + str(exc)))
    except sqlite3.OperationalError as exc:
        out.put((writer, "LOCKED:" + str(exc)))
    finally:
        ledger.close()


def s1_retry(path, writer, barrier, out, kill=None, watch=None):
    """S1b/S1c: append BATCHES batches, re-reading the tip after each refusal."""
    ledger = Ledger(path)
    if kill is not None:
        ledger.db.close()
        arm("INSERT INTO EVENTS", kill)
        ledger.db = sqlite3.connect(path, factory=KillAfter)
        ledger.append(latest_tip(path), [record(writer, 0, i) for i in range(BATCH)])
        raise RuntimeError("kill hook not reached")
    probed = None
    if watch is not None:
        observe(watch[1])
        ledger.db.close()
        ledger.db = sqlite3.connect(path, factory=Observed)
    stale = locked = 0
    try:
        barrier.wait()
        if watch is not None:
            probed = probe_and_count(path, watch[0])
        for b in range(BATCHES):
            batch = [record(writer, b, i) for i in range(BATCH)]
            for _ in range(RETRIES):
                try:
                    ledger.append(latest_tip(path), batch)
                    break
                except ValueError as exc:
                    if str(exc) != "unexpected tip":
                        raise
                    stale += 1
                except sqlite3.OperationalError as exc:
                    if not is_busy(exc):
                        raise
                    locked += 1
            else:
                out.put((writer, "GAVE_UP", stale, locked, Observed.waited, probed))
                return
        out.put((writer, "OK", stale, locked, Observed.waited, probed))
    except Exception as exc:  # reported, never swallowed
        out.put((writer, "ERROR:%s:%s" % (type(exc).__name__, exc), stale, locked,
                 Observed.waited, probed))
    finally:
        ledger.close()


def check_ledger(path, writers):
    """Independent full replay plus per-record placement checks."""
    tip = latest_tip(path)
    with closing(Ledger(path)) as ledger:
        _, events, digest = ledger.read(tip)
    problems = []
    if digest != tip:
        problems.append("tip")
    expected = {(w, b, i) for w in writers for b in range(BATCHES) for i in range(BATCH)}
    seen = {}
    for n, e in enumerate(events, 1):
        w, k = int(e.source[1:]), e.acquired
        key = (w, k // BATCH, k % BATCH)
        if key in seen:
            problems.append("duplicate %r" % (key,))
        seen[key] = n
    if set(seen) != expected:
        problems.append("missing %d extra %d" % (len(expected - set(seen)), len(set(seen) - expected)))
    for w in writers:
        starts = []
        for b in range(BATCHES):
            ns = [seen.get((w, b, i)) for i in range(BATCH)]
            if None in ns:
                continue
            if ns != list(range(ns[0], ns[0] + BATCH)):
                problems.append("batch %d/%d interleaved" % (w, b))
            starts.append(ns[0])
        if starts != sorted(starts):
            problems.append("writer %d order" % w)
    return len(events), problems


# --------------------------------------------------------------------- S2
def s2_writer(path, job, tip, stage_barrier, publish_barrier, out):
    store = SnapshotStore(path)
    try:
        stage_barrier.wait()
        try:
            staged = store.stage(job, tip)
        except Exception as exc:
            staged = None
            out.put((job, "STAGE_ERROR:%s:%s" % (type(exc).__name__, exc), ""))
        publish_barrier.wait()
        if staged is None:
            return
        if staged.status != "STAGED":
            out.put((job, "STAGE_" + staged.status, staged.detail))
            return
        result = store.publish(job, tip)
        out.put((job, result.status, result.snapshot))
    finally:
        store.close()


def s2_reader(path, tip, stop, out):
    store = SnapshotStore(path)
    seen = []
    try:
        while not stop.is_set() or not seen:
            snapshot, epoch = store.current()
            seen.append((snapshot, epoch, store.answer(snapshot, QUERY, tip).status))
    finally:
        store.close()
        out.put(("reader", seen))


# --------------------------------------------------------------------- S3
def s3_receiver(path, barrier, out, kill=None, watch=None):
    if kill is not None:
        arm("INSERT INTO SETTLEMENT", kill)
        db = sqlite3.connect(path, timeout=30, isolation_level=None, factory=KillAfter)
        settle.receive(db, settle.PIN)
        raise RuntimeError("kill hook not reached")
    factory, probed = sqlite3.Connection, None
    if watch is not None:
        observe(watch[1])
        factory = Observed
    with closing(sqlite3.connect(path, timeout=30, isolation_level=None, factory=factory)) as db:
        try:
            barrier.wait()
            if watch is not None:
                probed = probe_and_count(path, watch[0])
            out.put((settle.receive(db, settle.PIN), Observed.waited, probed))
        except Exception as exc:
            out.put(("ERROR:%s:%s" % (type(exc).__name__, exc), Observed.waited, probed))


# ----------------------------------------------------------------- driver
@dataclass(frozen=True)
class Trial:
    scenario: str
    trial: int
    results: tuple
    state: tuple
    problems: tuple


class Group:
    """Every process, barrier and stop event of one trial, always torn down.

    ``close`` sets the stop events, aborts the barriers so that no child stays
    blocked on them, joins against one deadline, then terminates, kills and
    joins again whatever is still alive. ``stuck`` lists the processes that
    needed terminate or kill.
    """

    def __init__(self, timeout=JOIN_SECONDS):
        self.c = ctx()
        self.timeout = timeout
        self.procs, self.barriers, self.stops, self.stuck = [], [], [], []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def barrier(self, n):
        b = self.c.Barrier(n)
        self.barriers.append(b)
        return b

    def stop(self):
        e = self.c.Event()
        self.stops.append(e)
        return e

    def start(self, target, *args, **kwargs):
        p = self.c.Process(target=target, args=args, kwargs=kwargs)
        self.procs.append(p)
        p.start()
        return p

    def collect(self, queue, expect):
        """Up to ``expect`` results before the deadline; a missing one is not an exception."""
        got, deadline = [], time.monotonic() + self.timeout
        while len(got) < expect:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                got.append(queue.get(timeout=min(left, 1.0)))
            except Empty:
                if not any(p.is_alive() for p in self.procs) and queue.empty():
                    break
        return got

    def wait_for(self, predicate):
        deadline = time.monotonic() + self.timeout
        while not predicate():
            if time.monotonic() > deadline:
                return False
            time.sleep(0.005)
        return True

    def close(self):
        for e in self.stops:
            e.set()
        for b in self.barriers:
            b.abort()
        deadline = time.monotonic() + self.timeout
        for p in self.procs:
            if p.pid is not None:
                p.join(max(0.0, deadline - time.monotonic()))
        for p in self.procs:
            if p.is_alive():
                self.stuck.append(p.pid)
                p.terminate()
                p.join(5)
            if p.is_alive():
                p.kill()
                p.join(5)

    def codes(self, procs=None):
        return tuple(p.exitcode for p in (self.procs if procs is None else procs))


def _missing(got, expect, problems):
    if len(got) != expect:
        problems.append("missing %d results" % (expect - len(got)))


def s1a(trial, root, timeout=JOIN_SECONDS):
    path = str(root / "s1a.sqlite")
    Ledger(path).close()
    problems = []
    with Group(timeout) as g:
        barrier, out = g.barrier(WRITERS), g.c.Queue()
        for w in range(WRITERS):
            g.start(s1_once, path, w, barrier, out)
        got = g.collect(out, WRITERS)
    _missing(got, WRITERS, problems)
    tip = latest_tip(path)
    with closing(Ledger(path)) as ledger:
        _, events, _ = ledger.read(tip)
    statuses = sorted(s for _, s in got)
    if statuses.count("OK") != 1 or statuses.count("REJECTED:unexpected tip") != WRITERS - 1:
        problems.append("statuses")
    winner = [w for w, s in got if s == "OK"]
    if len(events) != BATCH or not winner or {e.source for e in events} != {"w%d" % winner[0]}:
        problems.append("ledger")
    if any(g.codes()) or g.stuck:
        problems.append("exit codes %r stuck %r" % (g.codes(), g.stuck))
    return Trial("S1a", trial, tuple(sorted(got)), (len(events),), tuple(problems))


def s1b(trial, root, kill=False, timeout=JOIN_SECONDS):
    path = str(root / "s1b.sqlite")
    Ledger(path).close()
    survivors = list(range(1, WRITERS)) if kill else list(range(WRITERS))
    problems = []
    held_attempts = None
    with Group(timeout) as g:
        barrier, out = g.barrier(len(survivors)), g.c.Queue()
        watch = killer = None
        if kill:
            holding, release, probes = g.c.Event(), g.stop(), g.c.Value("i", 0)
            watch = (probes, release)
            killer = g.start(s1_retry, path, 0, None, out, kill=(holding, release))
            if not g.wait_for(holding.is_set):
                problems.append("killer never held the lock")
        procs = [g.start(s1_retry, path, w, barrier, out, watch=watch) for w in survivors]
        if kill:
            # The killer still holds the write lock: every survivor probes it now.
            if not g.wait_for(lambda: probes.value >= len(survivors)):
                problems.append("survivors did not all probe the held lock")
            held_attempts = probes.value
            release.set()
            killer.join(timeout)
        got = g.collect(out, len(survivors))
    _missing(got, len(survivors), problems)
    if kill and killer.exitcode != KILL_CODE:
        problems.append("killer exit %r" % killer.exitcode)
    if kill and [r[5] for r in got] != ["busy"] * len(got):
        problems.append("probes %r" % sorted({str(r[5]) for r in got}))
    count, placement = check_ledger(path, survivors)
    problems += placement
    if count != len(survivors) * BATCHES * BATCH:
        problems.append("count %d" % count)
    if sorted(r[1] for r in got) != ["OK"] * len(got):
        problems.append("statuses")
    if kill and sorted({r[4] for r in got}) not in (["after-release"], ["after-release", "busy"],
                                                    ["busy"]):
        problems.append("lock waits %r" % sorted({r[4] for r in got}))
    if any(g.codes(procs)) or g.stuck:
        problems.append("exit codes %r stuck %r" % (g.codes(procs), g.stuck))
    stale = sum(r[2] for r in got)
    locked = sum(r[3] for r in got)
    after = sum(r[4] == "after-release" for r in got)
    held_attempts = sum(r[5] == "busy" for r in got) if kill else None
    return Trial("S1c" if kill else "S1b", trial, tuple(sorted(got)),
                 (count, stale, locked, held_attempts, after), tuple(problems))


def s2(trial, root, timeout=JOIN_SECONDS):
    path = str(root / "s2.sqlite")
    with closing(SnapshotStore(path)) as store:
        tip = store.append(GENESIS, BASE)
        old = store.stage("seed", tip).snapshot
        if store.publish("seed", tip).status != "COMMITTED":
            raise RuntimeError("seed publication failed")
        tip = store.append(tip, MORE)
    problems = []
    with Group(timeout) as g:
        stage_barrier, publish_barrier = g.barrier(WRITERS), g.barrier(WRITERS)
        out, readers_out, stop = g.c.Queue(), g.c.Queue(), g.stop()
        readers = [g.start(s2_reader, path, tip, stop, readers_out) for _ in range(READERS)]
        procs = [g.start(s2_writer, path, "job%d" % w, tip, stage_barrier, publish_barrier, out)
                 for w in range(WRITERS)]
        got = g.collect(out, WRITERS)
        stop.set()
        seen = [r[1] for r in g.collect(readers_out, READERS)]
    _missing(got, WRITERS, problems)
    _missing(seen, READERS, problems)
    statuses = sorted(s for _, s, _ in got)
    if statuses.count("COMMITTED") != 1 or statuses.count("REBASE_REQUIRED") != WRITERS - 1:
        problems.append("statuses")
    winners = [snap for _, s, snap in got if s == "COMMITTED"]
    new = winners[0] if winners else None
    with closing(sqlite3.connect(path)) as db:
        pointer = db.execute("SELECT current, epoch FROM pointer").fetchone()
        log = db.execute("SELECT epoch, previous, current FROM pointer_log ORDER BY epoch").fetchall()
        snaps = db.execute("SELECT count(*) FROM snapshots").fetchone()[0]
    if pointer != (new, 2) or log != [(1, "", old), (2, old, new)] or snaps != 2:
        problems.append("pointer")
    allowed = {(old, 1), (new, 2)}
    reads = 0
    for views in seen:
        reads += len(views)
        epochs = [e for _, e, _ in views]
        if epochs != sorted(epochs):
            problems.append("epoch went back")
        if not {(s, e) for s, e, _ in views} <= allowed:
            problems.append("mixed view")
        if not {a for _, _, a in views} <= {"VERIFIED", "UNKNOWN"}:
            problems.append("answer")
    if any(g.codes(procs + readers)) or g.stuck:
        problems.append("exit codes %r stuck %r" % (g.codes(procs + readers), g.stuck))
    unknown = sum(a == "UNKNOWN" for views in seen for _, _, a in views)
    return Trial("S2", trial, tuple(sorted(got)), (pointer[1], snaps, reads, unknown),
                 tuple(problems))


def s3(trial, root, kill=False, timeout=JOIN_SECONDS):
    path = str(root / "s3.sqlite")
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        settle.create_schema(db)
    survivors = RECEIVERS - 1 if kill else RECEIVERS
    problems = []
    held_attempts = None
    with Group(timeout) as g:
        barrier, out = g.barrier(survivors), g.c.Queue()
        watch = killer = None
        if kill:
            holding, release, probes = g.c.Event(), g.stop(), g.c.Value("i", 0)
            watch = (probes, release)
            killer = g.start(s3_receiver, path, None, out, kill=(holding, release))
            if not g.wait_for(holding.is_set):
                problems.append("killer never held the lock")
        procs = [g.start(s3_receiver, path, barrier, out, watch=watch) for _ in range(survivors)]
        if kill:
            if not g.wait_for(lambda: probes.value >= survivors):
                problems.append("survivors did not all probe the held lock")
            release.set()
            killer.join(timeout)
        got = g.collect(out, survivors)
    _missing(got, survivors, problems)
    if kill and killer.exitcode != KILL_CODE:
        problems.append("killer exit %r" % killer.exitcode)
    with closing(sqlite3.connect(path)) as db:
        state = settle.rows(db)
    if sorted(r[0] for r in got) != ["ACCEPTED"] + ["DUPLICATE"] * (survivors - 1):
        problems.append("statuses")
    if kill and {r[1] for r in got} != {"after-release"}:
        problems.append("lock waits %r" % sorted({str(r[1]) for r in got}))
    if kill and [r[2] for r in got] != ["busy"] * len(got):
        problems.append("probes %r" % sorted({str(r[2]) for r in got}))
    if kill:
        held_attempts = sum(r[2] == "busy" for r in got)
    if state != (1, 1, 2):
        problems.append("rows")
    if any(g.codes(procs)) or g.stuck:
        problems.append("exit codes %r stuck %r" % (g.codes(procs), g.stuck))
    return Trial("S3k" if kill else "S3", trial, tuple(sorted(got, key=str)), state + (held_attempts,),
                 tuple(problems))


# ------------------------------------------- negative controls for ``Group``
def block_on_barrier(barrier, out):
    """Never completes on its own: the barrier has one party too many."""
    barrier.wait()
    out.put("passed")


def crash_before_result(out):
    os._exit(3)


def loop_until_stop(stop, out):
    while not stop.is_set():
        time.sleep(0.01)
    out.put("stopped")


def ignore_terminate(started):
    """Ignores SIGTERM so that only ``kill`` ends it (POSIX only)."""
    import signal
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    started.set()
    while True:
        time.sleep(1)


SCENARIOS = {
    "S1a": s1a,
    "S1b": s1b,
    "S1c": lambda t, r: s1b(t, r, kill=True),
    "S2": s2,
    "S3": s3,
    "S3k": lambda t, r: s3(t, r, kill=True),
}


def run(names=tuple(SCENARIOS), trials=TRIALS):
    report = []
    for name in names:
        for t in range(trials):
            with TemporaryDirectory() as tmp:
                report.append(SCENARIOS[name](t, Path(tmp)))
    return report


def summary(report):
    lines = []
    for name in SCENARIOS:
        rows = [r for r in report if r.scenario == name]
        if not rows:
            continue
        bad = sum(bool(r.problems) for r in rows)
        line = "%s trials=%d violations=%d" % (name, len(rows), bad)
        if name in ("S1b", "S1c"):
            line += " stale-tip-retries=%d lock-retries=%d" % (
                sum(r.state[1] for r in rows), sum(r.state[2] for r in rows))
        if name == "S1c":
            line += " held-lock-busy-probes=%d after-release=%d" % (
                sum(r.state[3] or 0 for r in rows), sum(r.state[4] for r in rows))
        if name == "S3k":
            line += " held-lock-busy-probes=%d" % sum(r.state[3] or 0 for r in rows)
        if name == "S2":
            line += " reads=%d unknown=%d" % (sum(r.state[2] for r in rows),
                                             sum(r.state[3] for r in rows))
        lines.append(line)
    return "\n".join(lines)


if __name__ == "__main__":
    result = run()
    print(summary(result))
    for r in result:
        if r.problems:
            print(r)
