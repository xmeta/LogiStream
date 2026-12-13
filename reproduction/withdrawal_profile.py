"""Fixed #74 audit comparison only. No user inputs, production cache or defaults."""
from dataclasses import replace
from itertools import product
import json
import platform
from time import perf_counter_ns
import tracemalloc

from logistream.core.ledger import DOMAIN, GENESIS, Ledger
from logistream.core.snapshot_txn import admit, raw, retract
from reproduction.withdrawal_audit import Row, _candidate, _facts, _sources, audit

METHODS = ("full", "index", "cache")
QUESTIONS = tuple(f"ancestor({x},{y})" for x, y in product(DOMAIN, repeat=2))


def fixture():
    edges = tuple(map(tuple, ("ab", "bc", "cd", "de", "ea", "ac", "ab", "fg", "gh")))
    prefix = []
    for i, edge in enumerate(edges):
        prefix.extend((raw(edge, source=f"source{i}"), admit(edge, len(prefix) + 1)))
    prefix.append(replace(raw(("b", "c")), status="REFUTED"))
    suffix = (retract(edges[5], 11), replace(retract(edges[4], 9), status="EXPIRE"),
              retract(edges[0], 1))
    return tuple(prefix), suffix


def _check(ok):
    if not ok:
        raise ValueError("fixture comparison failed")


def _run(store, prefix, suffix, method):
    _check(method in METHODS)
    stamps = [("start", perf_counter_ns())]
    old_tip = store.append(GENESIS, prefix)
    old, past, _ = store.read(old_tip)
    before, _ = _sources(past)
    stamps.append(("initial_history", perf_counter_ns()))
    previous = {q: _candidate(old, old_tip, q) for q in QUESTIONS}
    stamps.append(("prior_proofs", perf_counter_ns()))
    reverse = {}
    if method == "index":
        for q, answer in previous.items():
            if answer:
                for a in _facts(answer):
                    reverse.setdefault(before[a], []).append(q)
    stamps.append(("build_index", perf_counter_ns()))
    tip = store.append(old_tip, suffix)
    stamps.append(("append_update", perf_counter_ns()))
    current, events, _ = store.read(tip)
    _check(events == prefix + suffix and all(r.status in ("RETRACT", "EXPIRE") for r in suffix))
    after, objections = _sources(events)
    stamps.append(("current_replay", perf_counter_ns()))
    old_checked = 0
    for q, answer in previous.items():
        if answer:
            _check(not answer.recheck(current, tip, q))
            old_checked += 1
    stamps.append(("reject_stale", perf_counter_ns()))
    # All three report *which prior witness* was lost. Only the index
    # uses reverse lookup; the others classify by scanning the prior proof.
    if method == "index":
        affected = {q for r in suffix for q in reverse.get(r.ref, ())}
    else:
        affected = {q for q, p in previous.items() if p and
                    any(after.get(a) != before[a] for a in _facts(p))}
    stamps.append(("classify", perf_counter_ns()))
    rows = []
    searches = probes = 0
    for q, prior in previous.items():
        candidate = None
        search = method == "full" or (method == "index" and q in affected)
        if prior and not search:
            candidate = replace(prior, tip=tip, identity=current.identity, attempts=0, checks=0)
            probes += 1
            if not candidate.recheck(current, tip, q):
                _check(method == "cache")
                search = True
        if search:
            searches += 1
            candidate = _candidate(current, tip, q)
        if candidate is None:
            rows.append(Row(q, "lost" if prior else "absent", None, (), ()))
            continue
        _check(prior is not None)
        facts = _facts(candidate)
        origins = tuple(sorted(after[a] for a in facts))
        opposition = tuple(sorted(i for a in facts for i in objections.get(a, ())))
        route = "replacement" if q in affected else "rechecked"
        rows.append(Row(q, route, candidate, origins, opposition))
    stamps.append(("resolve", perf_counter_ns()))
    _check(all(not r.answer or r.answer.recheck(current, tip, r.text) for r in rows))
    _check(store.read(tip)[2] == tip)
    stamps.append(("final_check", perf_counter_ns()))
    stages = {name: end - start for (_, start), (name, end) in zip(stamps, stamps[1:])}
    stats = dict(old_rejected=old_checked, index_refs=sum(map(len, reverse.values())),
                 affected=len(affected), current_searches=searches, replay_probes=probes)
    return old_tip, tip, rows, stats, stages


def _closure(records):
    # Independent last-control reconstruction and positive-length Warshall.
    last = {r.ref: r.status for r in records if r.ref}
    live = {i: records[i-1].raw for i, s in last.items() if s == "ADMIT"}
    pairs = {tuple(x[7:-1].split(",")) for x in live.values()}
    for k in DOMAIN:
        pairs |= {(i, j) for i, j in product(DOMAIN, repeat=2)
                  if (i, k) in pairs and (k, j) in pairs}
    return live, {f"ancestor({x},{y})" for x, y in pairs}


def _validate(store, prefix, suffix, result):
    old_tip, tip, rows, stats, _ = result
    expected = audit(store, tip, len(prefix), old_tip)
    _check(expected.status == "OK" and len(expected.rows) == len(rows) == 64)
    _, before = _closure(prefix)
    live, after = _closure(prefix + suffix)
    _check(stats["old_rejected"] == len(before))
    _check({r.text for r in rows if r.answer} == after)
    _check({r.text for r in rows if r.route != "absent"} == before)
    for row, ref in zip(rows, expected.rows):
        _check((row.text, row.route, row.origins, row.objections) ==
               (ref.text, ref.route, ref.origins, ref.objections))
        if row.answer:
            leaves = {f"parent({x},{y})" for (_, x, y), r, _ in row.answer.proof if r == -1}
            _check({live[i] for i in row.origins} == leaves)
    return {label: sum(r.route == label for r in rows)
            for label in ("absent", "lost", "replacement", "rechecked")}


def sample(method, memory=False):
    prefix, suffix = fixture()
    _check(not tracemalloc.is_tracing())
    store = Ledger(":memory:")
    try:
        if memory:
            tracemalloc.start()
        try:
            result = _run(store, prefix, suffix, method)
            if memory:
                peak = tracemalloc.get_traced_memory()[1]
        finally:
            if memory:
                tracemalloc.stop()
        counts = _validate(store, prefix, suffix, result)
        history = store.db.execute("SELECT SUM(length(payload)+length(digest)) FROM events").fetchone()[0]
        _, tip, _, stats, stages = result
        metrics = (dict(peak_python_bytes=peak) if memory else
                   dict(phase_ns=stages, total_ns=sum(stages.values())))
        return dict(method=method, tip=tip, history_ascii_bytes=history, counts=counts,
                    **stats, **metrics)
    finally:
        store.close()


def report():
    timed = []
    for i in range(len(METHODS)):
        for name in METHODS[i:] + METHODS[:i]:
            timed.append(dict(round=i, **sample(name)))
    return dict(python=platform.python_version(), platform=platform.platform(),
                timed=timed, memory=[sample(name, True) for name in METHODS])


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
