"""Finite synthetic #90 view over a cooperative, quiescent append-only GKR Store."""
from dataclasses import dataclass
from datetime import date

from logistream.core import gkr as g, gkr_replay as replay

_BUDGET = 10_000
_LIMIT = 128


@dataclass(frozen=True)
class Cell:
    result: g.Result
    origins: tuple


@dataclass(frozen=True)
class Progress:
    status: str
    reason: str = ""
    selected: tuple = ()


def _supported(row):
    if row.tz != "UTC":
        return False
    if type(row) is g.Rule:
        return row.attribute == "age" and row.function == "completed_years"
    if type(row) is g.Fact:
        return row.attribute == "birth_date" and type(row.value) is date
    if type(row) is g.RuleException:
        return row.attribute == "age" and type(row.value) is int
    return type(row) is g.Retraction


def _cut(store, pin):
    if type(pin) is not replay.Snapshot or pin.owner() is not store:
        raise ValueError("wrong pin owner")
    if type(store) is not g.Store or len(store.log) > _LIMIT:
        raise ValueError("unsupported Store or history size")
    copy = replay._copy(store)
    if pin.contents != replay._key(tuple(copy.log)):
        raise ValueError("pin does not describe the current prefix")
    if any(not _supported(row) for row in copy.log):
        raise ValueError("unsupported history")
    return copy


def _cell(store, query):
    result = g.evaluate(store, query, _BUDGET)
    return Cell(result, tuple(store._ids[rid] for rid in result.deps))


class AgeView:
    """Do not use a failed advance or its old pin as the new current view."""

    def __init__(self, store, pin, queries):
        if (type(queries) is not tuple or not 1 <= len(queries) <= _LIMIT
                or any(type(q) is not g.Query or q.attribute != "age"
                       or q.context.tz != "UTC" for q in queries)
                or len(set(queries)) != len(queries)):
            raise ValueError("expected distinct finite UTC age queries")
        checked = _cut(store, pin)
        self._store = store
        self._queries = queries
        self._by_person = {}
        for q in queries:
            self._by_person.setdefault(q.entity, []).append(q)
        self._state = (pin, len(checked.log), {q: _cell(checked, q) for q in queries})

    def advance(self, previous, current):
        active, size, cells = self._state
        if previous is not active:
            return Progress("UNKNOWN", "previous pin is not this view's current pin")
        try:
            checked = _cut(self._store, current)
        except (TypeError, ValueError, OverflowError):
            return Progress("UNKNOWN", "current pin or history is unsupported")
        rows = checked.log
        if len(rows) <= size or replay._key(tuple(rows[:size])) != active.contents:
            return Progress("UNKNOWN", "expected a strict append of the previous prefix")

        dirty = set()
        for change in rows[size:]:
            if change.status == "Refuted":
                continue
            # The validated new index includes an earlier insertion in this
            # very suffix. A later withdrawal also adds its own provenance.
            row = checked._ids[change.target] if type(change) is g.Retraction else change
            if type(row) is g.Rule:
                # The mere presence of a rule can suppress direct fallback
                # even before its effective day. Do not prune by valid day.
                affected = self._queries
                window = False
            else:
                affected = self._by_person.get(row.entity, ())
                window = True
            dirty.update(q for q in affected if q.t_known >= change.known_at
                         and (not window or row.valid_from <= q.t_valid
                              and (row.valid_to is None or q.t_valid < row.valid_to)))
        selected = tuple(q for q in self._queries if q in dirty)
        new = dict(cells)
        for q in selected:
            new[q] = _cell(checked, q)
        # Replace the one in-process view only after the selected work finishes.
        self._state = (current, len(rows), new)
        return Progress("UPDATED", selected=selected)

    def read(self, pin, query):
        active, _, cells = self._state
        if pin is not active:
            return None
        try:
            _cut(self._store, pin)
            return cells.get(query)
        except (TypeError, ValueError, OverflowError):
            return None
