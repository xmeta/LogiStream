"""#208: cold rebuild of two cuts from synthetic raw bytes; not a benchmark."""
from dataclasses import asdict
from datetime import date
from hashlib import sha256
import json
from weakref import ref

from logistream.core.gkr import Context, Fact, Query, Retraction, Rule, Store, evaluate

RAW = (
    b'["rule","r","2026-01-01","spec"]',
    b'["fact","f0","2026-01-01","original","2000-01-01"]',
    b'["retract","u","2026-01-02","audit","f0"]',
    b'["fact","f1","2026-01-02","corrected","2001-01-01"]',
)
OLD_IDS = ("r", "f0")
CURRENT_IDS = ("r", "f0", "u", "f1")
VALID = date(2026, 7, 1)
OLD_KNOWN = date(2026, 1, 1)
CURRENT_KNOWN = date(2026, 1, 2)


def _decode(raw):
    kind, rid, known, evidence, *args = json.loads(raw)
    known = date.fromisoformat(known)
    if kind == "rule" and not args:
        return Rule(rid, "*", known, "UTC", evidence, "Verified",
                    "age", "completed_years", 1, OLD_KNOWN)
    if kind == "fact" and len(args) == 1:
        return Fact(rid, "A", known, "UTC", evidence, "Observed",
                    "birth_date", date.fromisoformat(args[0]), OLD_KNOWN)
    if kind == "retract" and len(args) == 1:
        return Retraction(rid, "A", known, "UTC", evidence, "Observed", args[0])
    raise ValueError("not a fixture record")


def _rebuild(length):
    store = Store()
    work = dict(stores_created=1, raw_rows_decoded=0, raw_bytes_decoded=0,
                rows_appended=0, source_index_entries_added=0)
    for raw in RAW[:length]:
        row = _decode(raw)
        work["raw_rows_decoded"] += 1
        work["raw_bytes_decoded"] += len(raw)
        previous = len(store._ids)
        store.append(row)
        work["rows_appended"] += 1
        if len(store._ids) != previous + 1 or store._ids.get(row.rid) is not row:
            raise RuntimeError("rebuilt source index entry missing")
        work["source_index_entries_added"] += 1
    return store, work


def _read(store, known, expected_ids, work):
    # The right answer obtained from a retained full store is not an old rebuild.
    if tuple(row.rid for row in store.log) != expected_ids:
        raise RuntimeError("restored prefix differs")
    query = Query("A", "age", VALID, known, Context("UTC"))
    answer = evaluate(store, query)
    work["evaluations"] = 1
    work["source_id_reads"] = 0
    evidence = []
    for rid in answer.deps:
        row = store._ids[rid]
        if row.rid != rid or row.known_at > known:
            raise RuntimeError("source outside the restored cut")
        evidence.append(row.evidence)
        work["source_id_reads"] += 1
    return dict(known=known.isoformat(), prefix_ids=expected_ids,
                answer=asdict(answer), sources=tuple(evidence), work=work)


def _require_reclaimed(store_ref):
    if store_ref() is not None:
        raise RuntimeError("previous derived store is still reachable")


def report():
    raw_sha = sha256(b"\n".join(RAW) + b"\n").hexdigest()
    warm, warm_work = _rebuild(len(CURRENT_IDS))
    # These are fresh Store objects, not views into the warm/full Store.
    warm_ref = ref(warm)
    del warm
    _require_reclaimed(warm_ref)

    old, old_work = _rebuild(len(OLD_IDS))
    old_receipt = _read(old, OLD_KNOWN, OLD_IDS, old_work)
    old_ref = ref(old)
    del old
    _require_reclaimed(old_ref)

    current, current_work = _rebuild(len(CURRENT_IDS))
    current_receipt = _read(current, CURRENT_KNOWN, CURRENT_IDS, current_work)
    if sha256(b"\n".join(RAW) + b"\n").hexdigest() != raw_sha:
        raise RuntimeError("retained raw bytes changed")
    # The index count is observed entry additions, not internal operation cost.
    return dict(scope="synthetic cold Store rebuild only", raw_sha256=raw_sha,
                valid=VALID.isoformat(), warm_reclaimed=True, old_reclaimed=True,
                warm_setup=warm_work, old=old_receipt, current=current_receipt,
                view_cache="not_exercised", performance="not_measured")


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True))
