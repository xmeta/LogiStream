"""Private reconstruction of the separate #87 completed-age set query.

This is neither the original patch nor an extension of the typed date API.
"""
from calendar import monthrange
from dataclasses import dataclass, field, replace
from datetime import date
from weakref import ReferenceType

from logistream.core import gkr as g
from logistream.core import gkr_replay as readonly

VERSION = "gkr-month-age-reconstruction/1"


def _birth_dates(rows):
    if not rows:
        raise g._Stop("no active birth evidence")
    attributes = {row.attribute for row in rows}
    if len(attributes) != 1:
        raise g._Stop("mixed birth precision")
    attribute = next(iter(attributes))
    for row in rows:
        if row.kind != "BaseHistorical":
            raise g._Stop("expected historical birth evidence")
        value = row.value
        if attribute == "birth_date":
            if type(value) is not date:
                raise g._Stop("invalid birth_date")
        elif not (type(value) is tuple and len(value) == 2
                  and type(value[0]) is int and 1 <= value[0] <= date.max.year
                  and type(value[1]) is int and 1 <= value[1] <= 12):
            raise g._Stop("invalid birth_month")
    if len({row.value for row in rows}) != 1:
        raise g._Stop("conflicting birth evidence")
    if attribute == "birth_date":
        return (rows[0].value,)
    year, month = rows[0].value
    return tuple(date(year, month, day) for day in range(1, monthrange(year, month)[1] + 1))


def evaluate_month_age_v1(store, q, budget=10_000):
    """Query both date and month records as a set, without changing the Store."""
    if type(store) is not g.Store or type(q) is not g.Query or q.attribute != "age":
        raise ValueError("expected Store and explicit age Query")
    rows, withdrawals = store._snapshot(q.t_known)
    env = g._Env(rows, q, g.Budget(budget), withdrawals)
    rule = None
    try:
        rule, _ = g._rule(env)
        if rule is None:
            raise g._Stop("no effective age rule")
        env.use(rule)
        if rule.function != "completed_years":
            raise g._Stop("unsupported age rule")
        exceptions = [row for row in rows if type(row) is g.RuleException
                      and row.entity == q.entity and row.attribute == q.attribute]
        active = tuple(g._scan(env, exceptions, lambda row: row.valid_from <= q.t_valid < row.valid_to))
        if active:
            for row in active:
                env.use(row)
            raise g._Stop("active age exception")
        births = [row for row in rows if type(row) is g.Fact and row.entity == q.entity
                  and row.attribute in ("birth_date", "birth_month")]
        live = tuple(g._scan(env, births, lambda row: row.valid_from <= q.t_valid
                            and (row.valid_to is None or q.t_valid < row.valid_to)))
        for row in live:
            env.use(row)
        candidates = _birth_dates(live)
        if "Unknown" in env.statuses:
            raise g._Stop("unknown input trust")
        if not env.budget.take(len(candidates)):
            raise g._Stop("budget exhausted")
        values = {g.completed_years(birth, q.t_valid, q.context.leap_birthday) for birth in candidates}
        if None in values:
            raise g._Stop("query precedes every possible birth" if values == {None}
                          else "query precedes some possible births")
    except g._Stop as stop:
        return g.Result(g.UNKNOWN, reason=stop.reason, deps=tuple(env.deps),
                        rule=(rule.rid, rule.version) if rule is not None else ())
    return g.Result(g.CONDITIONAL if env.assumptions else g.VALUE,
                    tuple(sorted(values)), assumptions=tuple(env.assumptions),
                    deps=tuple(env.deps), rule=(rule.rid, rule.version),
                    trust=g._derived_trust(env.statuses))


@dataclass(frozen=True)
class MonthEvidence:
    version: str
    snapshot: readonly.Snapshot = field(repr=False)
    query: g.Query
    budget: int
    precision: str
    result: g.Result
    inputs: tuple


def bind_month_age_v1(store, snapshot, q, budget=10_000):
    """Only bind to the caller's still-current pin in a quiescent local Store."""
    if (type(store) is not g.Store or type(snapshot) is not readonly.Snapshot
            or type(snapshot.owner) is not ReferenceType or snapshot.owner() is not store
            or type(q) is not g.Query or type(budget) is not int or budget < 0):
        return None
    try:
        clone = readonly._copy(store)
        if snapshot.contents != readonly._key(tuple(clone.log)):
            return None
        readonly._key(q)
        copied_q = replace(q, context=replace(q.context))
        result = evaluate_month_age_v1(clone, copied_q, budget)
        inputs = tuple(clone._ids[rid] for rid in result.deps)
        attributes = {row.attribute for row in inputs if type(row) is g.Fact}
        precision = ("none" if not attributes else "mixed" if len(attributes) > 1
                     else "month" if "birth_month" in attributes else "day")
        return MonthEvidence(VERSION, snapshot, copied_q, budget, precision, result, inputs)
    except (ValueError, TypeError, OverflowError):
        return None


def _receipt_key(evidence):
    # Raw inputs use the pin's exact depth budget, separate from the header.
    # Wrapping them in the header would reject valid boundary-depth raw records.
    header = readonly._key((evidence.version, evidence.query, evidence.budget,
                            evidence.precision, evidence.result))
    return header, readonly._key(evidence.inputs)


def replay_month_age_v1(store, snapshot, q, budget, candidate):
    """Check independently supplied scope, then return only the fresh computation."""
    if type(candidate) is not MonthEvidence or candidate.snapshot is not snapshot:
        return None
    fresh = bind_month_age_v1(store, snapshot, q, budget)
    if fresh is None:
        return None
    try:
        return fresh.result if _receipt_key(fresh) == _receipt_key(candidate) else None
    except ValueError:
        return None
