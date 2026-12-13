"""A fixed synthetic #35 stream, not a policy reader or production cache."""
from collections import Counter
from dataclasses import replace
import json
import platform
from random import Random
from time import perf_counter_ns

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, raw, retract
from reproduction.withdrawal_audit import Row, _candidate, _facts, _sources
from reproduction.withdrawal_profile import METHODS, QUESTIONS, _check, _closure, fixture

SEED = 74161


def batches():
    prefix, _ = fixture()
    yield prefix
    rng = Random(SEED)
    edge, ref, n = ("f", "g"), 15, len(prefix)
    for _ in range(9):
        yield (retract(("a", "c"), 11),)
        yield (replace(retract(("e", "a"), 9), status="EXPIRE"),)
        yield (retract(("a", "b"), 1),)
        n += 3
        new = ("f", "h" if edge[1] == "g" else "g")
        yield (retract(edge, ref), raw(new, source="correction"), admit(new, n + 2))
        edge, ref = new, n + 2
        chosen, source = rng.choice((("bc", 3), ("cd", 5), ("de", 7), ("gh", 17)))
        yield (retract(tuple(chosen), source),)
        yield (admit(tuple(chosen), source),)
        yield (admit(("e", "a"), 9),)
        yield (admit(("a", "b"), 1),)
        yield (admit(("a", "c"), 11),)
        n += 8


def _update(store, tip, batch, previous, reverse, method, counts):
    tip = store.append(tip, batch)
    snapshot, events, _ = store.read(tip)
    active, objections = _sources(events)
    affected = {q for r in batch if r.status in ("RETRACT", "EXPIRE")
                for q in reverse.get(r.ref, ())}
    # Even a re-admission may introduce new paths. Recompute every old miss.
    added = any(r.status == "ADMIT" for r in batch)
    rows, index = {}, {}
    for q in QUESTIONS:
        prior = previous.get(q)
        proof = None
        search = method == "full" or not prior or added
        if prior and prior.answer:
            counts["stale_checked"] += 1
            counts["stale_accepted"] += int(prior.answer.recheck(snapshot, tip, q))
            _check(counts["stale_accepted"] == 0)
            search = method == "full" or q in affected
            if not search:
                counts["replays"] += 1
                proof = replace(prior.answer, tip=tip, identity=snapshot.identity,
                                attempts=0, checks=0)
                if not proof.recheck(snapshot, tip, q):
                    _check(method == "cache")
                    search = True
        if search:
            counts["searches"] += 1
            proof = _candidate(snapshot, tip, q)
        if not proof:
            rows[q] = Row(q, "absent", None, (), ())
            continue
        _check(proof.recheck(snapshot, tip, q))
        facts = _facts(proof)
        origins = tuple(sorted(active[a] for a in facts))
        opposed = tuple(sorted(i for a in facts for i in objections.get(a, ())))
        rows[q] = Row(q, "supported", proof, origins, opposed)
        if method == "index":
            for i in origins:
                index.setdefault(i, []).append(q)
                counts["index_refs"] += 1
    _check(store.read(tip)[2] == tip)
    return tip, rows, index


def _score(history, rows, previous):
    # No solver state or ledger replay as input to the reference.
    live, expected = _closure(history)
    _check(set(rows) == set(QUESTIONS))
    _check({q for q, row in rows.items() if row.answer} == expected)
    replacements = 0
    for q in expected:
        row = rows[q]
        leaves = {f"parent({x},{y})" for (_, x, y), r, _ in row.answer.proof if r == -1}
        _check(row.origins == tuple(sorted(min(i for i, v in live.items() if v == leaf)
                                            for leaf in leaves)))
        _check(row.objections == tuple(i for i, e in enumerate(history, 1)
                                      if e.status == "REFUTED" and e.raw in leaves))
        if q in previous and any(i not in live for i in previous[q].origins):
            replacements += 1
    return len(expected), replacements


def run(method, rounds=9):
    _check(method in METHODS and type(rounds) is int and 1 <= rounds <= 9)
    store = Ledger(":memory:")
    history, previous, reverse, tip = [], {}, {}, GENESIS
    counts = Counter(searches=0, replays=0, index_refs=0, stale_checked=0, stale_accepted=0)
    initial_ns = update_ns = positives = replacements = 0
    try:
        source = batches()
        for version in range(1 + rounds * 9):
            batch = next(source)
            history.extend(batch)
            start = perf_counter_ns()
            tip, rows, reverse = _update(store, tip, batch, previous, reverse, method, counts)
            elapsed = perf_counter_ns() - start
            if version:
                update_ns += elapsed
            else:
                initial_ns = elapsed
            verified, changed = _score(history, rows, previous)
            positives += verified
            replacements += changed
            previous = rows
        return dict(method=method, tip=tip, records=len(history), versions=version + 1,
                    queries=(version + 1) * len(QUESTIONS), positives=positives,
                    replacements=replacements, initial_ns=initial_ns,
                    updates_ns=update_ns, total_ns=initial_ns + update_ns, **counts)
    finally:
        store.close()


if __name__ == "__main__":
    print(json.dumps(dict(seed=SEED, python=platform.python_version(),
                          results=[run(method) for method in METHODS]), indent=2))
