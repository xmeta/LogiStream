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

Not covered: power loss, non-POSIX platforms, network file systems, several
stores, rollback or policy changes in parallel, verifier-side state, lock time
or throughput, and any general linearisability claim.
"""
from contextlib import closing
from dataclasses import dataclass
import multiprocessing as mp
import os
from pathlib import Path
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
JOIN_SECONDS = 120
QUERY = "ancestor(a,b)"
BASE = (raw(("a", "b")), admit(("a", "b"), 1))
MORE = (raw(("b", "c")), admit(("b", "c"), 3))


def ctx():
    return mp.get_context("spawn")


class KillAfter(sqlite3.Connection):
    """Exit the process right after the first statement that starts with ``prefix``.

    The statement has run inside the caller's open write transaction, so the
    process dies holding the write lock with uncommitted rows.
    """
    prefix = None
    holding = None
    linger = 0.3

    def execute(self, sql, *args):
        cursor = super().execute(sql, *args)
        if KillAfter.prefix and sql.lstrip().upper().startswith(KillAfter.prefix):
            KillAfter.holding.set()
            time.sleep(KillAfter.linger)  # let the others queue on the lock
            os._exit(KILL_CODE)
        return cursor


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


def s1_retry(path, writer, barrier, out, kill=None):
    """S1b/S1c: append BATCHES batches, re-reading the tip after each refusal."""
    ledger = Ledger(path)
    if kill is not None:
        ledger.db.close()
        KillAfter.prefix, KillAfter.holding = "INSERT INTO EVENTS", kill
        ledger.db = sqlite3.connect(path, factory=KillAfter)
        ledger.append(latest_tip(path), [record(writer, 0, i) for i in range(BATCH)])
        raise RuntimeError("kill hook not reached")
    barrier.wait()
    stale = locked = 0
    try:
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
                except sqlite3.OperationalError:
                    locked += 1
            else:
                out.put((writer, "GAVE_UP", stale, locked))
                return
        out.put((writer, "OK", stale, locked))
    except Exception as exc:  # reported, never swallowed
        out.put((writer, "ERROR:%s:%s" % (type(exc).__name__, exc), stale, locked))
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
def s3_receiver(path, barrier, out, kill=None):
    if kill is not None:
        KillAfter.prefix, KillAfter.holding = "INSERT INTO SETTLEMENT", kill
        db = sqlite3.connect(path, timeout=30, isolation_level=None, factory=KillAfter)
        settle.receive(db, settle.PIN)
        raise RuntimeError("kill hook not reached")
    with closing(sqlite3.connect(path, timeout=30, isolation_level=None)) as db:
        barrier.wait()
        try:
            out.put(settle.receive(db, settle.PIN))
        except Exception as exc:
            out.put("ERROR:%s:%s" % (type(exc).__name__, exc))


# ----------------------------------------------------------------- driver
@dataclass(frozen=True)
class Trial:
    scenario: str
    trial: int
    results: tuple
    state: tuple
    problems: tuple


def _run(procs, out, expect):
    for p in procs:
        p.start()
    got = [out.get(timeout=JOIN_SECONDS) for _ in range(expect)]
    for p in procs:
        p.join(JOIN_SECONDS)
    return got, tuple(p.exitcode for p in procs)


def s1a(trial, root):
    c = ctx()
    path = str(root / "s1a.sqlite")
    Ledger(path).close()
    barrier, out = c.Barrier(WRITERS), c.Queue()
    procs = [c.Process(target=s1_once, args=(path, w, barrier, out)) for w in range(WRITERS)]
    got, codes = _run(procs, out, WRITERS)
    tip = latest_tip(path)
    with closing(Ledger(path)) as ledger:
        _, events, _ = ledger.read(tip)
    statuses = sorted(s for _, s in got)
    problems = []
    if statuses.count("OK") != 1 or statuses.count("REJECTED:unexpected tip") != WRITERS - 1:
        problems.append("statuses")
    winner = [w for w, s in got if s == "OK"]
    if len(events) != BATCH or not winner or {e.source for e in events} != {"w%d" % winner[0]}:
        problems.append("ledger")
    if any(codes):
        problems.append("exit codes %r" % (codes,))
    return Trial("S1a", trial, tuple(sorted(got)), (len(events),), tuple(problems))


def s1b(trial, root, kill=False):
    c = ctx()
    path = str(root / "s1b.sqlite")
    Ledger(path).close()
    survivors = list(range(1, WRITERS)) if kill else list(range(WRITERS))
    barrier, out = c.Barrier(len(survivors)), c.Queue()
    procs = []
    if kill:
        holding = c.Event()
        killer = c.Process(target=s1_retry, args=(path, 0, barrier, out, holding))
        killer.start()
        if not holding.wait(JOIN_SECONDS):
            raise RuntimeError("killer never held the lock")
    procs = [c.Process(target=s1_retry, args=(path, w, barrier, out)) for w in survivors]
    got, codes = _run(procs, out, len(survivors))
    problems = []
    if kill:
        killer.join(JOIN_SECONDS)
        if killer.exitcode != KILL_CODE:
            problems.append("killer exit %r" % killer.exitcode)
    count, placement = check_ledger(path, survivors)
    problems += placement
    if count != len(survivors) * BATCHES * BATCH:
        problems.append("count %d" % count)
    if sorted(s for _, s, _, _ in got) != ["OK"] * len(survivors):
        problems.append("statuses")
    if any(codes):
        problems.append("exit codes %r" % (codes,))
    stale = sum(r[2] for r in got)
    locked = sum(r[3] for r in got)
    return Trial("S1c" if kill else "S1b", trial, tuple(sorted(got)), (count, stale, locked),
                 tuple(problems))


def s2(trial, root):
    c = ctx()
    path = str(root / "s2.sqlite")
    with closing(SnapshotStore(path)) as store:
        tip = store.append(GENESIS, BASE)
        old = store.stage("seed", tip).snapshot
        assert store.publish("seed", tip).status == "COMMITTED"
        tip = store.append(tip, MORE)
    stage_barrier, publish_barrier = c.Barrier(WRITERS), c.Barrier(WRITERS)
    out, readers_out, stop = c.Queue(), c.Queue(), c.Event()
    readers = [c.Process(target=s2_reader, args=(path, tip, stop, readers_out))
               for _ in range(READERS)]
    for r in readers:
        r.start()
    jobs = ["job%d" % w for w in range(WRITERS)]
    procs = [c.Process(target=s2_writer, args=(path, j, tip, stage_barrier, publish_barrier, out))
             for j in jobs]
    got, codes = _run(procs, out, WRITERS)
    stop.set()
    seen = [readers_out.get(timeout=JOIN_SECONDS)[1] for _ in readers]
    for r in readers:
        r.join(JOIN_SECONDS)
    problems = []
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
    if any(codes) or any(r.exitcode for r in readers):
        problems.append("exit codes")
    unknown = sum(a == "UNKNOWN" for views in seen for _, _, a in views)
    return Trial("S2", trial, tuple(sorted(got)), (pointer[1], snaps, reads, unknown),
                 tuple(problems))


def s3(trial, root, kill=False):
    c = ctx()
    path = str(root / "s3.sqlite")
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        settle.create_schema(db)
    survivors = RECEIVERS - 1 if kill else RECEIVERS
    barrier, out = c.Barrier(survivors), c.Queue()
    problems = []
    if kill:
        holding = c.Event()
        killer = c.Process(target=s3_receiver, args=(path, barrier, out, holding))
        killer.start()
        if not holding.wait(JOIN_SECONDS):
            raise RuntimeError("killer never held the lock")
    procs = [c.Process(target=s3_receiver, args=(path, barrier, out)) for _ in range(survivors)]
    got, codes = _run(procs, out, survivors)
    if kill:
        killer.join(JOIN_SECONDS)
        if killer.exitcode != KILL_CODE:
            problems.append("killer exit %r" % killer.exitcode)
    with closing(sqlite3.connect(path)) as db:
        state = settle.rows(db)
    if sorted(got) != ["ACCEPTED"] + ["DUPLICATE"] * (survivors - 1):
        problems.append("statuses")
    if state != (1, 1, 2):
        problems.append("rows")
    if any(codes):
        problems.append("exit codes %r" % (codes,))
    return Trial("S3k" if kill else "S3", trial, tuple(sorted(got)), state, tuple(problems))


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
