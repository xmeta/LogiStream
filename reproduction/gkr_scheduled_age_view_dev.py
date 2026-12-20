"""Bind one finite #90 age cell and recomputed schedule to one current pin."""
from dataclasses import dataclass

from logistream.core.gkr_replay import Snapshot
from reproduction.gkr_finite_age_view_dev import AgeView, Cell, Progress
from reproduction.gkr_next_age_change_dev import AgeSchedule, Change


@dataclass(frozen=True)
class ScheduledCell:
    snapshot: Snapshot
    current: Cell
    schedule: Change


class ScheduledAgeView:
    """Single-query development view for a cooperative, quiescent Store."""

    def __init__(self, store, snapshot, query, through):
        schedule = AgeSchedule(store, snapshot, query, through)
        if schedule.read(store, snapshot).status == "UNKNOWN":
            raise ValueError("initial schedule unavailable")
        self._store = store
        self._query = query
        self._through = through
        self._age = AgeView(store, snapshot, (query,))
        self._binding = (snapshot, schedule)

    def advance(self, previous, current):
        active, _ = self._binding
        if previous is not active:
            return Progress("UNKNOWN", "previous pin is not the paired view's pin")
        # Plan first: the owned AgeView must not advance without a valid schedule.
        schedule = AgeSchedule(self._store, current, self._query, self._through)
        if schedule.read(self._store, current).status == "UNKNOWN":
            return Progress("UNKNOWN", "current schedule unavailable")
        progress = self._age.advance(previous, current)
        if progress.status == "UPDATED":
            self._binding = (current, schedule)
        return progress

    def read(self, snapshot):
        active, schedule = self._binding
        if snapshot is not active:
            return None
        cell = self._age.read(snapshot, self._query)
        planned = schedule.read(self._store, snapshot)
        if cell is None or planned.status == "UNKNOWN":
            return None
        return ScheduledCell(snapshot, cell, planned)
