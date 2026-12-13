"""Local #86 replay, not a credential, wire format or currentness service."""
from dataclasses import dataclass, fields, replace
from datetime import date
from weakref import ReferenceType, ref

from logistream.core.gkr import (
    Completeness, Context, Event, Fact, Query, Result, Retraction, Rule,
    RuleException, Store, evaluate,
)


@dataclass(frozen=True, eq=False)
class Snapshot:
    owner: ReferenceType
    contents: tuple


@dataclass(frozen=True, eq=False)
class BoundResult:
    version: str
    snapshot: Snapshot
    query: Query
    budget: int
    result: Result
    inputs: tuple  # (record id, evidence, status) in Result.deps order


_ROWS = (Fact, Event, Rule, RuleException, Completeness, Retraction)


def _key(x, depth=0):
    """Exact immutable subset, including bool vs int; no repr-based identity."""
    if depth > 8:
        raise ValueError("unsupported nesting")
    t = type(x)
    if t in (str, bool, int, date, type(None)):
        return t, x
    if t is tuple:
        return t, tuple(_key(item, depth + 1) for item in x)
    if t in _ROWS + (Query, Context, Result):
        return t, tuple(_key(getattr(x, f.name), depth + 1) for f in fields(t))
    raise ValueError("unsupported GKR replay value")


def _copy(store):
    if type(store) is not Store or type(store.log) is not list or type(store._ids) is not dict:
        raise ValueError("expected local store")
    rows = tuple(store.log)
    if len(rows) != len(store._ids):
        raise ValueError("inconsistent record index")
    clone = Store()
    for row in rows:
        if type(row) not in _ROWS:
            raise ValueError("unsupported record")
        _key(row)
        if store._ids.get(row.rid) is not row:
            raise ValueError("inconsistent record index")
        clone.append(replace(row))
    return clone


def pin(store):
    """Independent caller checkpoint for a single-writer, quiescent Store."""
    try:
        return Snapshot(ref(store), _key(tuple(_copy(store).log)))
    except (ValueError, TypeError, OverflowError):
        return None


def bind(store, snapshot, query, budget):
    """None means no binding. A bound UNKNOWN is still a deferral."""
    if (type(snapshot) is not Snapshot or type(snapshot.owner) is not ReferenceType
            or snapshot.owner() is not store
            or type(query) is not Query or type(budget) is not int or budget < 0):
        return None
    try:
        clone = _copy(store)
        if snapshot.contents != _key(tuple(clone.log)):
            return None
        _key(query)
        q = replace(query, context=replace(query.context))
        result = evaluate(clone, q, budget)
        _key(result)
        inputs = tuple((rid, clone._ids[rid].evidence, clone._ids[rid].status)
                       for rid in result.deps)
        return BoundResult("gkr-replay/1", snapshot, q, budget, result, inputs)
    except (ValueError, TypeError, OverflowError):
        return None


def replay(store, snapshot, query, budget, candidate):
    """Only return the *fresh* result on exact agreement with caller inputs."""
    if (type(candidate) is not BoundResult or candidate.snapshot is not snapshot
            or type(candidate.version) is not str or candidate.version != "gkr-replay/1"):
        return None
    fresh = bind(store, snapshot, query, budget)
    if fresh is None:
        return None

    def payload(item):
        return _key((item.query, item.budget, item.result, item.inputs))

    try:
        return fresh.result if payload(fresh) == payload(candidate) else None
    except ValueError:
        return None
