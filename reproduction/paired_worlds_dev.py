"""Paired synthetic development worlds, no serving or external test data."""
from collections import Counter
from dataclasses import replace
import json

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, raw, retract
from reproduction.withdrawal_audit import Row, _candidate, _facts, _sources
from reproduction.withdrawal_profile import QUESTIONS, _check, _closure


def _observe(store, tip, batch, previous):
    # Store contains only this prefix. Neither the suffix nor a world label is
    # a parameter to this producer. Never replay historical queries at final tip.
    tip = store.append(tip, batch)
    snap, records, _ = store.read(tip)
    origins, objections = _sources(records)
    rejected = 0
    for row in previous:
        if row.answer:
            _check(not row.answer.recheck(snap, tip, row.text))
            rejected += 1
    rows = []
    for q in QUESTIONS:
        answer = _candidate(snap, tip, q)
        leaves = _facts(answer) if answer else ()
        rows.append(Row(q, "supported" if answer else "absent", answer,
                        tuple(sorted(origins[a] for a in leaves)),
                        tuple(sorted(i for a in leaves for i in objections.get(a, ())))))
    return tip, records, tuple(rows), rejected


def _prefix(store):
    records = []
    for edge in ("ab", "ab", "bc", "be", "dc"):
        pair = tuple(edge)
        records.extend((raw(pair, source="sensor-" + edge), admit(pair, len(records) + 1)))
    first = _observe(store, GENESIS, records, ())
    objection = replace(raw(("a", "b"), "review", 3), status="REFUTED")
    second = _observe(store, first[0], [objection], first[2])
    third = _observe(store, second[0], [retract(("a", "b"), 1, 4)], second[2])
    return first, second, third


def _trace(corrected_edge):
    store = Ledger(":memory:")
    try:
        prefix = _prefix(store)
        tip, records, rows, _ = prefix[-1]
        suffix = [retract(("a", "b"), 3, 5), raw(corrected_edge, "followup", 5),
                  admit(corrected_edge, len(records) + 2, 5)]
        return (*prefix, _observe(store, tip, suffix, rows))
    finally:
        store.close()


def _score(frame, direct, indirect):
    tip, records, rows, rejected = frame
    live, reachable = _closure(records)
    _check(len(rows) == len(QUESTIONS) and tuple(r.text for r in rows) == QUESTIONS)
    _check({r.text for r in rows if r.answer} == reachable)
    true_edges = {f"parent({x},{y})" for x, y in direct}
    true_queries = {f"ancestor({x},{y})" for x, y in direct + indirect}
    objections = {i: e.raw for i, e in enumerate(records, 1) if e.status == "REFUTED"}
    supported, wrong, lucky, opposed = [], [], [], []
    for row in rows:
        if not row.answer:
            continue
        leaves = {f"parent({x},{y})" for (_, x, y), r, _ in row.answer.proof if r == -1}
        _check(row.origins == tuple(sorted(min(i for i, v in live.items() if v == a)
                                           for a in leaves)))
        _check(row.objections == tuple(i for i, v in objections.items() if v in leaves))
        supported.append(row.text)
        if row.objections:
            opposed.append(row.text)
        if row.text not in true_queries:
            wrong.append(row.text)
        elif not leaves <= true_edges:
            lucky.append(row.text)
    counts = dict(queries=len(rows), formal_matches=len(rows), proofs=len(supported),
                  stale_rejected=rejected, active_reports=len(live),
                  source_versions=len({records[i-1].source for i in live}),
                  wrong_reports=sum(v not in true_edges for v in live.values()),
                  objections=len(objections),
                  wrong_objections=sum(v in true_edges for v in objections.values()),
                  wrong_conclusions=len(wrong), true_via_wrong_premise=len(lucky),
                  unproved_true=len(true_queries - reachable))
    return dict(tip=tip, counts=counts, wrong=wrong, lucky=lucky,
                missing=sorted(true_queries - reachable), opposed=opposed)


def report():
    left = _trace(("a", "b"))
    right = _trace(("a", "d"))
    _check(left[:3] == right[:3])
    results = {
        "L": [_score(f, ("ab", "bc", "be", "dc"), ("ac", "ae")) for f in left],
        "R": [_score(f, ("ad", "bc", "be", "dc"), ("ac",)) for f in right],
    }
    totals = Counter()
    for frames in results.values():
        for frame in frames:
            totals.update(frame["counts"])
    return dict(totals=dict(totals), worlds=results)


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
