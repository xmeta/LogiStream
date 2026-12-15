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
from dataclasses import fields
from datetime import date
from hashlib import sha256
import json
from unittest.mock import patch

from logistream.core.gkr import Context, Query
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


def _digest(value):
    def typed(item):
        if type(item) is date:
            return {"date": item.isoformat()}
        return {"record": type(item).__name__,
                "fields": {f.name: getattr(item, f.name) for f in fields(item)}}

    raw = json.dumps(value, default=typed, sort_keys=True, separators=(",", ":"),
                     allow_nan=False).encode("utf-8")
    return sha256(raw).hexdigest()


def _matches_query(query, expected):
    # Even a cache hit must bind the exact context. Do not let a comparison
    # override (including one on a nested field) stand in for a typed value.
    return (type(query) is Query and type(query.context) is Context
            and type(query.t_valid) is date and type(query.t_known) is date
            and all(type(value) is str for value in (
                query.entity, query.attribute, query.context.tz,
                query.context.calendar, query.context.leap_birthday))
            and query == expected)


def _checked_read(replay, args, observe):
    """One dispatch per attempt, including an interrupted cache miss."""
    # Independent of the route's _query builder and the returned answer.
    person, valid, known = args
    expected = Query(person, "age", day(valid), day(known), Context("UTC"))
    read = replay._read
    reads = replay.trace[-1]["reads"]
    before = len(reads)
    dispatched = active = completed = observed = False
    failure = None

    def evaluate(store, query):
        nonlocal observed, failure
        if not active or observed or not _matches_query(query, expected):
            raise ValueError("fixed read evaluation differs from plan")
        observed = True
        try:
            return observe(store, query)
        except _InjectedObserveError as exc:
            failure = exc
            raise

    def checked(query, valid):
        nonlocal dispatched, active, completed
        if (dispatched or type(valid) is not date or not _matches_query(query, expected)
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
    commands = tuple(_plan())
    if fault is not None and (type(fault) is not tuple or len(fault) != 2
                              or type(fault[0]) is not int
                              or not 0 <= fault[0] < len(commands)
                              or type(fault[1]) is not str
                              or fault[1] not in routes.PEOPLE):
        raise ValueError("expected fixed operation index and subject")
    replay = routes._Replay(route)
    observe = routes.observe
    attempts, committed = [], []
    for ordinal, (kind, args) in enumerate(commands):
        for attempt in (1, 2):
            before_version = replay.state[0]
            entered = returned = 0
            injected = None

            def instrumented(store, query):
                nonlocal entered, returned, injected
                entered += 1
                if attempt == 1 and fault == (ordinal, query.entity):
                    if injected is not None:
                        raise ValueError("repeated injection in one attempt")
                    injected = _InjectedObserveError()
                    raise injected
                answer = observe(store, query)
                returned += 1
                return answer

            try:
                if kind == "publish":
                    with patch.object(routes, "observe", instrumented):
                        replay.publish(*args)
                    detail = deepcopy(replay.trace[-1])
                else:
                    detail = _checked_read(replay, args, instrumented)
            except _InjectedObserveError as exc:
                # A same-class failure from the route or evaluator is not our control.
                if exc is not injected:
                    raise
                outcome = "injected_observe_failure"
            else:
                if injected is not None:
                    raise ValueError("injected failure did not propagate")
                outcome = "committed"
                committed.append({"operation": ordinal, "attempt": attempt, "kind": kind,
                                  "generation": replay.state[0], "detail": detail})
            attempts.append({"operation": ordinal, "attempt": attempt, "kind": kind,
                             "generation_before": before_version, "outcome": outcome,
                             "observe_started": entered, "observe_returned": returned})
            if outcome == "committed":
                break
    return {"schema": _SCHEMA, "scope": deepcopy(_SCOPE), "route": route,
            "input_sha256": _digest([_SCHEMA, commands]),
            "fault_sha256": _digest([_SCHEMA, fault]),
            "attempts": attempts, "committed": committed}


def require_same_inputs(left, right):
    """Reject receipts from another schema, workload order or fault control."""
    keys = ("input_sha256", "fault_sha256")
    for item in (left, right):
        if (item.get("schema") != _SCHEMA or item.get("scope") != _SCOPE
                or any(type(item.get(k)) is not str or len(item[k]) != 64 for k in keys)):
            raise ValueError("incompatible receipt metadata")
    if any(left[k] != right[k] for k in keys):
        raise ValueError("receipt inputs differ")
