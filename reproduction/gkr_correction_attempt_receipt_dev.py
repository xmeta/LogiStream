"""#208 fixed public #215 replay, with attempt receipts distinct from commits.

One observe_started is one entry into the replay's <observe> hook (including
injected failures); observe_returned counts successful hook returns, including
domain UNKNOWN. These are counts, not elapsed time or rule firings. On a
successful publish the trace also reports copies and new appends as record
counts; these are *committed* fields, not attempted append instrumentation.
Source lookup, snapshot visits, cache accounting, allocation, and receipt
overhead are neither measured nor implied to be zero.
"""
from copy import deepcopy
from dataclasses import fields, is_dataclass
from datetime import date
from hashlib import sha256
import json
from unittest.mock import patch

from logistream.core.gkr import Context, Query, Store
from reproduction import gkr_correction_routes_dev as routes
from reproduction.gkr_correction_dev import BATCHES, CASES, day


_SCHEMA = "gkr-fixed-attempt-v1"
_SCOPE = {
    "attempt_counts": {"observe_started": "hook entries", "observe_returned": "hook returns"},
    "committed_publish_counts": {"copied": "old records", "appended": "new records"},
    "elapsed_time": None,
    "peak_rss": None,
}


class _InjectedObserveError(Exception):
    pass


def _plan():
    for prefix, batch in enumerate(BATCHES, 1):
        yield "publish", (batch,)
        for when, person, valid, known, _ in CASES:
            if when == prefix:
                yield "read", (person, valid, known)


def _encode(value):
    def typed(item):
        if type(item) is date:
            return {"date": item.isoformat()}
        return {"record": type(item).__name__,
                "fields": {f.name: getattr(item, f.name) for f in fields(item)}}

    return json.dumps(value, default=typed, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _digest(value):
    return sha256(_encode(value)).hexdigest()


def _same(value, expected):
    """Compare the fixed fixture structurally, before any coercive equality."""
    if type(value) is not type(expected):
        return False
    if is_dataclass(expected):
        return all(_same(getattr(value, f.name), getattr(expected, f.name))
                   for f in fields(expected))
    if type(expected) is dict:
        return (all(type(k) is str for k in value) and value.keys() == expected.keys()
                and all(_same(value[k], v) for k, v in expected.items()))
    if type(expected) in (tuple, list):
        return len(value) == len(expected) and all(map(_same, value, expected))
    return type(expected) in (str, int, date, type(None)) and value == expected


def _require_source(store, rows):
    if (type(store) is not Store or not _same(store.log, rows)
            or type(store._ids) is not dict or len(store._ids) != len(rows)
            or any(type(key) is not str for key in store._ids)
            or any(store._ids.get(row.rid) is not row for row in store.log)):
        raise ValueError("fixed route source differs from plan")


def _expected_work(route, commands):
    """Cache policy for the fixed UTC stream, independent of _Replay and its trace."""
    people = frozenset("ABC")  # #215 population, not inferred from future reads.
    cached = set()
    copied = 0
    for kind, args in commands:
        if kind == "publish":
            batch, = args
            current = batch[0].known_at
            affected = {p for p in people if route == "full"
                        or any(row.entity in ("*", p) for row in batch)}
            refresh = affected if route in ("full", "limited") else set()
            invalidated = cached & affected
            cached = (cached - affected) | refresh
            yield {"invalidated": sorted(invalidated), "refreshed": sorted(refresh),
                   "copied": copied, "appended": len(batch)}
            copied += len(batch)
        else:
            person, valid, known = args
            if day(known) != current:
                path = "history"
            elif valid != 2:
                path = "boundary"
            elif route == "direct":
                path = "direct"
            elif person in cached:
                path = "hit"
            else:
                path = "miss"
                cached.add(person)
            yield {"path": path}


def _require_work(detail, expected):
    for key, want in expected.items():
        if not _same(detail[key], want):
            raise ValueError("fixed route work differs from plan")


def _checked_publish(replay, batch, work, observe, rows):
    """Check actual refresh calls and the cells retained/installed by this replay."""
    version, prior, cells = replay.state
    installed = {p: value for p, value in cells.items() if p not in work["invalidated"]}
    values = deepcopy(installed)
    pending = iter(work["refreshed"])
    stage = routes._stage
    staged = None

    def checked_stage(old, additions):
        nonlocal staged
        if old is not prior or staged is not None:
            raise ValueError("fixed route staging differs from plan")
        staged = stage(old, additions)
        if staged is prior:
            raise ValueError("fixed route reused live store")
        _require_source(staged, rows)
        return staged

    def refresh(store, query):
        person = next(pending, None)
        if (person is None or store is not staged or not _same(
                query, Query(person, "age", day(2), batch[0].known_at, Context("UTC")))):
            raise ValueError("fixed route refresh differs from plan")
        installed[person] = observe(store, query)
        values[person] = deepcopy(installed[person])
        return installed[person]

    with patch.object(routes, "_stage", checked_stage), patch.object(routes, "observe", refresh):
        replay.publish(batch)
    generation, current, actual = replay.state
    # This fixture stores the answer objects directly. Equal values do not
    # distinguish a retained cell from a refresh that was computed but discarded.
    if (type(generation) is not int or generation != version + 1 or current is not staged
            or next(pending, None) is not None or not _same(actual, values)
            or any(actual[p] is not value for p, value in installed.items())):
        raise ValueError("fixed route cache differs from plan")
    return deepcopy(replay.trace[-1])


def _checked_read(replay, args, observe):
    """One dispatch per attempt, including an interrupted cache miss."""
    # Independent of the route's _query builder and the returned answer.
    person, valid, known = args
    expected = Query(person, "age", day(valid), day(known), Context("UTC"))
    read = replay._read
    cached = deepcopy(replay.state[2])
    evaluated = None
    reads = replay.trace[-1]["reads"]
    before = len(reads)
    dispatched = active = completed = observed = False
    failure = None

    def evaluate(store, query):
        nonlocal observed, failure, evaluated
        if not active or observed or not _same(query, expected):
            raise ValueError("fixed read evaluation differs from plan")
        observed = True
        try:
            result = observe(store, query)
            evaluated = deepcopy(result)
            return result
        except _InjectedObserveError as exc:
            failure = exc
            raise

    def checked(query, valid):
        nonlocal dispatched, active, completed
        if (dispatched or type(valid) is not date or not _same(query, expected)
                or valid != day(2)):
            raise ValueError("fixed read dispatch differs from plan")
        dispatched = active = True
        try:
            answer = read(query, valid)
            completed = True
            return answer
        finally:
            active = False

    with patch.object(replay, "_read", checked), patch.object(routes, "observe", evaluate):
        try:
            answer = replay.read(*args)
        except _InjectedObserveError as exc:
            if (failure is not exc or not dispatched or completed
                    or replay.trace[-1]["reads"] is not reads or len(reads) != before):
                raise ValueError("fixed read failure differs from plan") from exc
            raise
    if (not completed or failure is not None or replay.trace[-1]["reads"] is not reads
            or len(reads) != before + 1):
        raise ValueError("fixed read trace differs from plan")
    subject, path = reads[-1]
    if (type(subject) is not str or subject != person or type(path) is not str
            or observed != (path != "hit")):
        raise ValueError("fixed read trace differs from plan")
    if path == "miss":
        cached[person] = evaluated
    if (not _same(replay.state[2], cached)
            or not _same(answer, evaluated if observed else cached[person])):
        raise ValueError("fixed route read cache differs from plan")
    return {"answer": answer, "path": path}


def run(route, *, fault=None):
    """Replay actual routes once; optionally fail once at (operation index, subject).

    The same fixed input digest applies to all routes. Fault controls have a
    separate digest. Operation indices are zero-based; attempts are one-based
    within an operation. A failure is retried immediately once. A control may
    not trigger on a cache hit or a route that does not evaluate that subject.
    Unexpected errors propagate; never report them as successful execution.
    Single-threaded development instrumentation only.
    """
    receipt, _ = _run_commands(route, deepcopy(tuple(_plan())), fault=fault)
    return receipt


def _run_commands(route, commands, *, fault=None):
    """Execute a caller-owned fixed plan or restart segment on an empty replay."""
    # The candidate receives the records in commands, never the reference copies.
    batches = iter(deepcopy(BATCHES))
    rows = []
    if fault is not None and (type(fault) is not tuple or len(fault) != 2
                              or type(fault[0]) is not int
                              or not 0 <= fault[0] < len(commands)
                              or type(fault[1]) is not str
                              or fault[1] not in routes.PEOPLE):
        raise ValueError("expected fixed operation index and subject")
    if type(route) is not str or route not in ("direct", "full", "limited", "lazy"):
        raise ValueError("unknown fixed route")
    replay = routes._Replay(route)
    version, initial, cells = replay.state
    if type(version) is not int or version or initial.log or initial._ids or cells or replay.trace:
        raise ValueError("fixed route must start empty")
    observe = routes.observe
    attempts, committed = [], []
    steps = zip(commands, _expected_work(route, commands), strict=True)
    for ordinal, ((kind, args), work) in enumerate(steps):
        target = rows + list(next(batches)) if kind == "publish" else rows
        for attempt in (1, 2):
            prior_state = replay.state
            before_version, prior, cells = prior_state
            saved_cells = deepcopy(cells)
            _require_source(prior, rows)
            entered = returned = 0
            injected = None

            def instrumented(store, query):
                nonlocal entered, returned, injected
                if kind == "read" and store is not prior:
                    raise ValueError("fixed route read store differs from plan")
                _require_source(store, target)
                entered += 1
                if attempt == 1 and fault == (ordinal, query.entity):
                    if injected is not None:
                        raise ValueError("repeated injection in one attempt")
                    injected = _InjectedObserveError()
                    raise injected
                try:
                    answer = observe(store, query)
                finally:
                    _require_source(store, target)
                returned += 1
                return answer

            try:
                if kind == "publish":
                    detail = _checked_publish(replay, args[0], work, instrumented, target)
                else:
                    detail = _checked_read(replay, args, instrumented)
            except _InjectedObserveError as exc:
                # A same-class failure from the route or evaluator is not our control.
                if exc is not injected:
                    raise
                if replay.state is not prior_state or not _same(cells, saved_cells):
                    raise ValueError("fixed route failure changed state")
                outcome = "injected_observe_failure"
            else:
                if injected is not None:
                    raise ValueError("injected failure did not propagate")
                if kind == "read" and replay.state is not prior_state:
                    raise ValueError("fixed route read replaced state")
                _require_source(replay.state[1], target)
                _require_work(detail, work)
                outcome = "committed"
                committed.append({"operation": ordinal, "attempt": attempt, "kind": kind,
                                  "generation": replay.state[0], "detail": detail})
            finally:
                _require_source(prior, rows)
            attempts.append({"operation": ordinal, "attempt": attempt, "kind": kind,
                             "generation_before": before_version, "outcome": outcome,
                             "observe_started": entered, "observe_returned": returned})
            if outcome == "committed":
                break
        rows = target
    return {"schema": _SCHEMA, "scope": deepcopy(_SCOPE), "route": route,
            "input_sha256": _digest([_SCHEMA, commands]),
            "fault_sha256": _digest([_SCHEMA, fault]),
            "attempts": attempts, "committed": committed}, replay


def require_same_inputs(left, right):
    """Reject receipts from another schema, workload order or fault control."""
    keys = ("input_sha256", "fault_sha256")
    for item in (left, right):
        if (item.get("schema") != _SCHEMA or item.get("scope") != _SCOPE
                or any(type(item.get(k)) is not str or len(item[k]) != 64 for k in keys)):
            raise ValueError("incompatible receipt metadata")
    if any(left[k] != right[k] for k in keys):
        raise ValueError("receipt inputs differ")
