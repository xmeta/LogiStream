"""Pinned, single-writer #35 research audit. Not a serving or policy API."""
from dataclasses import dataclass, replace
from itertools import product
import sqlite3

from logistream.core.ledger import Answer, DOMAIN, Ledger, parse, solve, transition


@dataclass(frozen=True)
class Row:
    text: str
    route: str
    answer: Answer | None
    origins: tuple
    objections: tuple


@dataclass(frozen=True)
class Audit:
    status: str
    tip: str = ""
    reverse: tuple = ()
    rows: tuple = ()


def _sources(records):
    history, active, objections = [], {}, {}
    for i, record in enumerate(records, 1):
        transition(history, active, record)
        if record.status == "REFUTED":
            objections.setdefault(parse(record.raw, "parent"), []).append(i)
    # Choose one witness, not one independent probability per source.
    origins = {}
    for i in sorted(active):
        origins.setdefault(active[i], i)
    return origins, objections


def _candidate(snapshot, tip, text):
    answer = solve(snapshot, tip, text)
    if answer.status == "NONDERIVED":
        return None
    if not answer.recheck(snapshot, tip, text):
        raise ValueError("inconclusive search")
    # The solver includes unrelated facts and earlier conclusions. Slice and
    # renumber before indexing or replaying an otherwise unaffected proof.
    needed = {len(answer.proof) - 1}
    for i in reversed(range(len(answer.proof))):
        if i in needed:
            needed.update(answer.proof[i][2])
    index = {old: new for new, old in enumerate(sorted(needed))}
    nodes = tuple((a, r, tuple(index[j] for j in refs))
                  for i, (a, r, refs) in enumerate(answer.proof) if i in index)
    result = replace(answer, proof=nodes)
    if not result.recheck(snapshot, tip, text):
        raise ValueError("invalid slice")
    return result


def _facts(answer):
    return tuple(a for a, r, _ in answer.proof if r == -1)


def audit(store, tip, version, old_tip):
    """Only an externally pinned standalone ledger and deletion-only suffix."""
    if type(store) is not Ledger or type(tip) is not str or type(old_tip) is not str:
        return Audit("UNKNOWN")
    try:
        tables = store.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        if tables != [("events",)] or store.db.in_transaction:
            return Audit("UNKNOWN")
        old, prefix, digest = store.read(tip, version)
        new, records, _ = store.read(tip)
        changes = records[len(prefix):]
        if (digest != old_tip or not changes or
                any(r.status not in ("RETRACT", "EXPIRE") for r in changes)):
            return Audit("UNKNOWN")
        before, _ = _sources(prefix)
        after, objections = _sources(records)
        previous, reverse = {}, {}
        for x, y in product(DOMAIN, repeat=2):
            text = f"ancestor({x},{y})"
            answer = _candidate(old, old_tip, text)
            previous[text] = answer
            if answer is not None:
                for fact in _facts(answer):
                    reverse.setdefault(before[fact], []).append(text)
        affected = {q for r in changes for q in reverse.get(r.ref, ())}
        rows = []
        for text, answer in previous.items():
            if answer is None:
                # Removing premises cannot create a positive Horn derivation.
                rows.append(Row(text, "absent", None, (), ()))
                continue
            if answer.recheck(new, tip, text):
                raise ValueError("old envelope accepted")
            if text in affected:
                current = _candidate(new, tip, text)
                if current is None:
                    rows.append(Row(text, "lost", None, (), ()))
                    continue
                route = "replacement"
            else:
                current = replace(answer, tip=tip, identity=new.identity, attempts=0, checks=0)
                route = "rechecked"
            if not current.recheck(new, tip, text):
                raise ValueError("current proof failed")
            facts = _facts(current)
            support = tuple(sorted(after[a] for a in facts))
            opposed = tuple(sorted(i for a in facts for i in objections.get(a, ())))
            rows.append(Row(text, route, current, support, opposed))
        if store.read(tip)[2] != tip:
            return Audit("UNKNOWN")
        return Audit("OK", tip, tuple((k, tuple(v)) for k, v in sorted(reverse.items())), tuple(rows))
    except (ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
        return Audit("UNKNOWN")
