"""Synthetic #76: an objection, correction and repeated evidence, prefix by prefix."""
from collections import Counter
from dataclasses import replace
import json

from logistream.core.ledger import GENESIS, Ledger, transition
from logistream.core.snapshot_txn import admit, raw, retract
from reproduction.paired_worlds_dev import _observe, _score
from reproduction.withdrawal_profile import _check


def decisions(frame):
    _, records, rows, _ = frame
    history, active = [], {}
    for record in records:
        transition(history, active, record)
    # Only parent(a,b) can be disputed in this fixed stream.
    sources = [records[i-1].source for i in active if records[i-1].raw == "parent(a,b)"]
    return {name: frozenset(r.text for r in rows if r.answer and (not r.objections or allow))
            for name, allow in (("all", True), ("rows", len(sources) >= 2),
                                ("sources", len(set(sources)) >= 2))}


def stream(store, correction):
    # Yield each result before appending anything else.

    batch = []
    for edge in ("ab", "ab", "bc", "be", "dc"):
        batch.extend((raw(tuple(edge), "sensor-" + edge), admit(tuple(edge), len(batch)+1)))
    ab = ("a", "b")
    frame = _observe(store, GENESIS, batch, ())
    yield frame
    for delta in ([replace(raw(ab, "review", 3), status="REFUTED")], [retract(ab, 1, 4)]):
        frame = _observe(store, frame[0], delta, frame[2])
        yield frame
    delta = [retract(ab, 3, 5), raw(correction, "followup", 5),
             admit(correction, len(frame[1])+2, 5)]
    frame = _observe(store, frame[0], delta, frame[2])
    yield frame
    refs = []
    for t in (6, 7):
        refs.append(len(frame[1])+1)
        frame = _observe(store, frame[0], [raw(ab, "sensor-ab", t), admit(ab, refs[-1], t)], frame[2])
        yield frame
    for t, ref in enumerate(refs, 8):
        frame = _observe(store, frame[0], [retract(ab, ref, t)], frame[2])
        yield frame


def produce(correction):
    store = Ledger(":memory:")
    try:
        return [(frame, decisions(frame)) for frame in stream(store, correction)]
    finally:
        store.close()


def report():
    traces = {"L": produce(("a", "b")), "R": produce(("a", "d"))}
    _check(traces["L"][:3] == traces["R"][:3])
    totals = {name: Counter() for name in ("all", "rows", "sources")}
    output = []
    for world, trace in traces.items():
        truth = (("ab", "bc", "be", "dc"), ("ac", "ae")) if world == "L" else (
            ("ad", "bc", "be", "dc"), ("ac",))
        for step, (frame, choices) in enumerate(trace, 1):
            audit = _score(frame, *truth)
            c = audit["counts"]
            stats = {}
            for name, chosen in choices.items():
                stats[name] = dict(queries=c["queries"], answered=len(chosen),
                                   wrong=len(chosen.intersection(audit["wrong"])),
                                   lucky=len(chosen.intersection(audit["lucky"])),
                                   held=c["proofs"]-len(chosen),
                                   absent=c["queries"]-c["proofs"])
                totals[name].update(stats[name])
            output.append(dict(world=world, step=step, tip=frame[0],
                               stale_rejected=c["stale_rejected"], stats=stats))
    return dict(rows=output, totals=totals)


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
