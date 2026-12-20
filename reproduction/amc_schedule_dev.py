"""#103: count SQLite event rows returned, not CPU time or physical I/O."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import SnapshotStore
from reproduction.amc_cycle_dev import QUESTIONS, _online, _published, batches, expected


def _preflight(*, now, deadline, expected_raw, observed_raw, spent, extra, budget):
    """Classify a synthetic dispatch only; never stage, publish or charge.

    The caller owns one artificial clock, verified (tip, watermark) receipts,
    and the exact declared spend retained by its current rolling window.
    """
    if type(now) is not int or type(deadline) is not int or min(now, deadline) < 0:
        raise ValueError("expected nonnegative synthetic ticks")
    reasons = set()
    if now >= deadline:
        reasons.add("deadline")
    if expected_raw is None or observed_raw is None:
        reasons.add("source unavailable")
    elif observed_raw != expected_raw:
        reasons.add("source moved")
    if not budget.admits(spent, extra):
        reasons.add("budget")
    return frozenset(reasons)


def _compare(store, policy, width):
    if policy not in ("periodic", "threshold") or width not in (12, 64):
        raise ValueError("fixed dev grid only")
    rows = Counter()

    def meter(cursor, row):
        if tuple(d[0] for d in cursor.description) == ("n", "payload", "digest"):
            rows[phase] += 1
        return row

    tip, prefix, pending = GENESIS, (), 0
    history, versions, online, failures = [], [], [], []
    questions = QUESTIONS[:width]
    phase = "ingest"
    store.db.row_factory = meter
    try:
        for cycle, batch in enumerate(batches(), 1):
            phase = "ingest"
            if batch:
                tip = store.append(tip, batch)
                prefix += batch
                pending += len(batch)
            history.append((tip, prefix))
            due = cycle % 2 == 1 if policy == "periodic" else pending >= 2
            if due:
                phase = "consolidate"
                job = f"cycle-{cycle}"
                staged = store.stage(job, tip)
                if staged.status != "STAGED":
                    raise ValueError("incomplete schedule")
                published = store.publish(job, tip)
                if (published.status != "COMMITTED" or published.snapshot != staged.snapshot
                        or store.current() != (published.snapshot, len(versions) + 1)):
                    raise ValueError("wrong publication")
                versions.append((tip, published.snapshot))
                pending = 0
            phase = "query"
            # No policy changes. Never use a stale version after a raw update.
            version = versions[-1][1] if versions and versions[-1][0] == tip else None
            if not version:
                online.append(cycle)
                view = store.ledger.read(tip)
            answers = []
            for text in questions:
                try:
                    answers.append(_published(store, version, tip, text) if version
                                   else _online(view, text))
                except ValueError:
                    answers.append(None)
            oracle = expected(cycle)
            failures.extend((cycle, q) for q, a in zip(questions, answers, strict=True)
                            if a != oracle.get(q, ()))

        # Restore all retained publications once, then verify all raw prefixes.
        phase = "rebuild"
        for _, version in versions:
            if store.rebuild(version, tip).status != "COMMITTED":
                raise ValueError("rebuild failed")
        phase = "retention"
        for original, records in history:
            if store.ledger.read(tip, len(records))[1:] != (records, original):
                raise ValueError("prefix changed")
    finally:
        store.db.row_factory = None
    return dict(policy=policy, width=width, questions=len(history) * width,
                failures=failures, online=online, publications=len(versions),
                tips=[t for t, _ in history], event_rows=dict(rows))


def run():
    reports = []
    with TemporaryDirectory() as tmp:
        for width in (12, 64):
            for policy in ("periodic", "threshold"):
                with closing(SnapshotStore(Path(tmp) / f"{policy}-{width}")) as store:
                    reports.append(_compare(store, policy, width))
    timelines = {tuple(r["tips"]) for r in reports}
    if len(timelines) != 1 or len(next(iter(timelines))) != 5:
        raise ValueError("input history mismatch")
    return reports


if __name__ == "__main__":
    reports = run()
    print(json.dumps(reports, sort_keys=True))
    if any(r["failures"] for r in reports):
        raise SystemExit(1)
