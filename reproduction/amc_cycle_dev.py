"""#103: finite dev preflight, not a performance comparison or sealed run."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import SnapshotStore, admit, raw, retract
from reproduction.withdrawal_audit import _candidate, _facts, _sources
from reproduction.withdrawal_profile import QUESTIONS


ROUTES = ("no_consolidation", "replay_per_query", "periodic_snapshot")
# Outer driver calls only. Not CPU, wall time or internal logical work.
CAPS = {"ingest": 1, "replay": 64, "consolidation": 2, "query": 64}


def charge(calls, phase):
    if calls[phase] >= CAPS[phase]:
        raise ValueError("cycle call budget exceeded")
    calls[phase] += 1


def batches():
    yield (raw(("a", "b"), "s1"), admit(("a", "b"), 1),
           raw(("b", "c"), "s2"), admit(("b", "c"), 3))
    yield ()
    yield (retract(("b", "c"), 3),)
    yield (raw(("b", "d"), "s2", 4), admit(("b", "d"), 6, 5))
    yield ()


def expected(cycle):
    # Hand-specified positive paths and original source IDs. No solver calls.
    table = {"ancestor(a,b)": (1,)}
    if cycle in (1, 2):
        table.update({"ancestor(b,c)": (3,), "ancestor(a,c)": (1, 3)})
    if cycle in (4, 5):
        table.update({"ancestor(b,d)": (6,), "ancestor(a,d)": (1, 6)})
    return table


def _online(view, text):
    snap, records, tip = view
    proof = _candidate(snap, tip, text)
    if proof is None:
        return ()  # finite nonderivation, never a negative proof
    origins, _ = _sources(records)
    return tuple(sorted(origins[f] for f in _facts(proof)))


def _published(store, version, tip, text):
    if not version:
        return None
    result = store.answer(version, text, tip)
    if result.snapshot == version:
        if result.status == "VERIFIED":
            return tuple(map(int, result.detail.split(",")))
        if result.status == "NOT_IN_SNAPSHOT":
            return ()
    return None


def _run(route, db):
    snapshots = route == "periodic_snapshot"
    ledger = db.ledger if snapshots else db
    tip, prefix, epoch = GENESIS, (), 0
    trace, history = [], []
    for cycle, batch in enumerate(batches(), 1):
        # Finish all questions before requesting the next batch.
        calls = Counter()
        if batch:
            charge(calls, "ingest")
            tip = db.append(tip, batch)
            prefix += batch
        version = None
        if snapshots:
            job = f"dev-{cycle}"
            charge(calls, "consolidation")
            candidate = db.stage(job, tip)
            if candidate.status == "STAGED":
                charge(calls, "consolidation")
                published = db.publish(job, tip)
                if published.status == "COMMITTED" and published.snapshot == candidate.snapshot:
                    version = published.snapshot
                    epoch += 1
                    if db.current() != (version, epoch):
                        raise ValueError("wrong published version")
        elif route == "no_consolidation":
            charge(calls, "replay")
            view = ledger.read(tip)
        answers = []
        for text in QUESTIONS:
            if route == "replay_per_query":
                charge(calls, "replay")
                view = ledger.read(tip)
            charge(calls, "query")
            try:
                answer = _published(db, version, tip, text) if snapshots else _online(view, text)
            except ValueError:
                answer = None  # inconclusive proof or invalid reply, still in denominator
            answers.append(answer)
        oracle = expected(cycle)
        failures = []
        positives = {}
        for text, answer in zip(QUESTIONS, answers, strict=True):
            wanted = oracle.get(text, ())
            if answer:
                positives[text] = answer
            if answer != wanted:
                failures.append(dict(text=text, observed=answer, expected=wanted))
        history.append((prefix, tip, version))
        trace.append(dict(cycle=cycle, tip=tip, records=len(prefix), snapshot=version,
                          calls=dict(calls), questions=len(answers), failures=failures,
                          positives=positives, abstained=answers.count(None)))
    # Postflight only: do not pass the final tip to an earlier query.
    for cycle, (records, digest, version) in enumerate(history, 1):
        _, restored, actual = ledger.read(tip, len(records))
        if (restored, actual) != (records, digest):
            raise ValueError("raw prefix mismatch")
        if version:
            if _published(db, version, tip, "ancestor(a,b)") != (1,):
                raise ValueError("old version unavailable")
            if cycle <= 2 and db.answer(version, "ancestor(a,c)", tip).status != "UNKNOWN":
                raise ValueError("withdrawn support visible")
    return trace


def run():
    if len(set(QUESTIONS)) != 64 or len(QUESTIONS) != 64:
        raise ValueError("unexpected question set")
    traces = {}
    with TemporaryDirectory() as tmp:
        for route in ROUTES:
            backend = SnapshotStore if route == "periodic_snapshot" else Ledger
            with closing(backend(Path(tmp) / route)) as db:
                traces[route] = _run(route, db)
    timelines = {tuple(row["tip"] for row in rows) for rows in traces.values()}
    if len(timelines) != 1 or len(next(iter(timelines))) != 5:
        raise ValueError("different histories")
    rows = [row for trace in traces.values() for row in trace]
    return dict(profile="amc-cycle-dev/1", traces=traces, cost_measured=False,
                outer_caps_per_cycle=CAPS,
                questions=sum(row["questions"] for row in rows),
                failures=sum(len(row["failures"]) for row in rows))


if __name__ == "__main__":
    result = run()
    print(json.dumps(result, sort_keys=True, indent=2))
    if result["failures"]:
        raise SystemExit(1)
