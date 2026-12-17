"""Finite, local next change of a fixed-knowledge UTC age query."""
from dataclasses import dataclass, replace
from datetime import date
from weakref import ReferenceType

from logistream.core import gkr as g, gkr_replay as replay
from reproduction.gkr_finite_age_view_dev import _cut


@dataclass(frozen=True)
class Change:
    status: str
    through: date | None = None
    at: date | None = None
    before: replay.BoundResult | None = None
    after: replay.BoundResult | None = None
    evaluated: int = 0


def _meaning(item):
    result = item.result
    day = item.query.t_valid.isoformat()
    # These native diagnostics echo the query date, not a changing reason.
    for prefix in ("no birth_date known for ", "no age known for ",
                   "no rule version effective at "):
        if result.reason == prefix + day:
            result = replace(result, reason=prefix.rstrip())
            break
    return replay._key((result, item.inputs))


def _days(rows, query, through):
    first = query.t_valid
    days = {first}

    def add(day):
        if day is not None and first < day <= through:
            days.add(day)

    for row in rows:
        if row.known_at > query.t_known:
            break
        if row.status == "Refuted":
            continue
        if type(row) is g.Rule:
            add(row.effective_from)
        elif type(row) in (g.Fact, g.RuleException) and row.entity == query.entity:
            # Keep even withdrawn rows: their boundaries can change dependencies.
            add(row.valid_from)
            add(row.valid_to)
            if type(row) is g.Fact:
                birth = row.value
                add(birth)
                for year in range(max(first.year, birth.year), through.year + 1):
                    try:
                        anniversary = birth.replace(year=year)
                    except ValueError:
                        anniversary = (date(year, 2, 28) if
                                       query.context.leap_birthday == "feb28"
                                       else date(year, 3, 1))
                    add(anniversary)
    return sorted(days)


class AgeSchedule:
    """Private appointment; callers still supply the trusted current Store pin."""

    def __init__(self, store, pin, query, through):
        self._store = store
        self._pin = pin
        self._result = self._plan(query, through)

    def _plan(self, query, through):
        if (type(self._pin) is not replay.Snapshot
                or type(self._pin.owner) is not ReferenceType
                or type(query) is not g.Query or query.attribute != "age"
                or query.context.tz != "UTC" or type(through) is not date
                or not 0 <= (through - query.t_valid).days <= 3660):
            return Change("UNKNOWN")
        try:
            replay._key(query)
            query = replace(query, context=replace(query.context))
            clone = _cut(self._store, self._pin)
            days = _days(clone.log, query, through)
            before = None
            for evaluated, day in enumerate(days, 1):
                q = replace(query, t_valid=day)
                result = g.evaluate(clone, q, 10_000)
                if result.reason == "budget exhausted":
                    return Change("UNKNOWN", evaluated=evaluated)
                replay._key(result)
                inputs = tuple((rid, clone._ids[rid].evidence, clone._ids[rid].status)
                               for rid in result.deps)
                after = replay.BoundResult("gkr-replay/1", self._pin, q, 10_000, result, inputs)
                if before is not None and _meaning(before) != _meaning(after):
                    return Change("CHANGE", through, day, before, after, evaluated)
                before = after
            return Change("NO_CHANGE_THROUGH", through, before=before, evaluated=len(days))
        except (TypeError, ValueError, OverflowError):
            return Change("UNKNOWN")

    def read(self, store, current_pin):
        if (self._result.status == "UNKNOWN" or store is not self._store
                or current_pin is not self._pin):
            return Change("UNKNOWN")
        try:
            _cut(store, current_pin)
        except (TypeError, ValueError, OverflowError):
            return Change("UNKNOWN")
        return self._result
