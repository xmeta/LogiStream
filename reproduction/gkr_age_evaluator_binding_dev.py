"""Development #88 diagnostic: current trusted in-process date evaluator, not proof."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from types import FunctionType

from logistream.core import gkr, gkr_replay


# Trusted bootstrap must load the expected implementation before importing this
# module. These are exact loaded callables, not caller-declared file digests.
def _bindings():
    g = vars(gkr)
    r = vars(gkr_replay)
    table = g.get("RULES")
    store, budget = g.get("Store"), g.get("Budget")
    classes = (
        store, budget,
        *(g.get(name) for name in ("Query", "Context", "Rule", "Fact", "Result")),
        r.get("Snapshot"), r.get("BoundResult"),
    )
    calls = (
        *(g.get(name) for name in (
            "evaluate", "_rule", "_scan", "_fact", "_fact_key", "_age",
            "completed_years", "_leap", "_weakest", "_derived_trust",
        )),
        *(r.get(name) for name in (
            "pin", "bind", "replay", "evaluate", "_key", "_copy",
        )),
        vars(store).get("_snapshot") if type(store) is type else None,
        vars(budget).get("take") if type(budget) is type else None,
        table.get("completed_years") if type(table) is dict else None,
    )
    return table, classes, calls


_BOOT_RULES, _BOOT_TYPES, _BOOT_CALLS = _bindings()
_BOOT = (
    tuple((fn, fn.__code__) for fn in _BOOT_CALLS)
    if type(_BOOT_RULES) is dict and all(type(cls) is type for cls in _BOOT_TYPES)
    and all(type(fn) is FunctionType for fn in _BOOT_CALLS)
    else None
)
_CLOCK = ("UTC", "gregorian")
_POLICIES = ("feb28", "mar1")


def _current():
    if _BOOT is None:
        return False
    table, classes, calls = _bindings()
    return (
        table is _BOOT_RULES
        and all(cls is original for cls, original in zip(classes, _BOOT_TYPES))
        and all(type(fn) is FunctionType and fn is original and fn.__code__ is code
                for fn, (original, code) in zip(calls, _BOOT))
    )


@dataclass(frozen=True, eq=False)
class Receipt:
    owner: object
    bound: gkr_replay.BoundResult


class FixedAgeHost:
    """One trusted owner, one rule + observed birth, one fixed date query."""

    def __init__(self, store, query, budget, rule_id, rule_version):
        self._token = object()
        self._source = store
        self._query = query
        self._budget = budget
        self._snapshot = None
        self._issued = None
        self._rule = (rule_id, rule_version)
        if not _current() or type(store) is not gkr.Store or type(query) is not gkr.Query:
            return
        if type(rule_id) is not str or type(rule_version) is not int:
            return
        if (type(budget) is not int or budget < 1
                or type(query.context) is not gkr.Context or query.attribute != "age"
                or (query.context.tz, query.context.calendar) != _CLOCK
                or query.context.leap_birthday not in _POLICIES):
            return
        if tuple(map(type, store.log)) != (gkr.Rule, gkr.Fact):
            return  # no implicit fallback, exception, withdrawal, or other profile
        rule, birth = store.log
        if ((rule.rid, rule.version) != self._rule
                or (rule.attribute, rule.function, rule.status) !=
                   ("age", "completed_years", "Verified")
                or rule.tz != "UTC"
                or (birth.entity, birth.attribute, birth.kind, birth.status, birth.tz) !=
                   (query.entity, "birth_date", "BaseHistorical", "Observed", "UTC")
                or type(birth.value) is not date):
            return
        self._deps = (rule.rid, birth.rid)
        self._snapshot = gkr_replay.pin(store)
        if not _current():
            self._snapshot = None

    def _value(self, result):
        if (type(result) is gkr.Result
                and (result.status, result.kind, result.trust, result.rule, result.deps) ==
                (gkr.VALUE, "Derived", "Inferred", self._rule, self._deps)
                and type(result.value) is int):
            return result
        return None

    def offer(self):
        if self._snapshot is None or not _current():
            return None
        bound = gkr_replay.bind(self._source, self._snapshot, self._query, self._budget)
        if not _current() or bound is None or self._value(bound.result) is None:
            return None
        self._issued = Receipt(self._token, bound)
        return self._issued

    def check(self, candidate):
        if (self._snapshot is None or not _current() or type(candidate) is not Receipt
                or candidate is not self._issued or candidate.owner is not self._token):
            return None
        result = gkr_replay.replay(self._source, self._snapshot, self._query,
                                   self._budget, candidate.bound)
        return self._value(result) if _current() else None
