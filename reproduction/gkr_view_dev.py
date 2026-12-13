"""Fixed synthetic #90 view experiment, not a mutable cache API."""
import json
from datetime import date
from itertools import product

from logistream.core.gkr import (
    Context, Fact, Query, Retraction, Rule, RuleException, Store, evaluate,
)


def day(n):
    return date(2024, 3, n)


GRID = tuple(Query(person, "age", day(v), day(k), Context("UTC"))
             for person, v, k in product("pq", range(1, 6), range(1, 7)))


def batches():
    yield (Rule("v1", "*", day(1), "UTC", "spec", "Verified",
                "age", "completed_years", 1, day(1)),
           Fact("bq", "q", day(1), "UTC", "source", "Observed",
                "birth_date", date(2000, 3, 3), day(1)))
    yield (Fact("bp", "p", day(2), "UTC", "source", "Reported",
                "birth_date", date(2001, 3, 3), day(1)),)
    yield (Retraction("undo", "p", day(3), "UTC", "audit", "Observed", "bp"),
           Fact("fixed", "p", day(3), "UTC", "audit", "Observed",
                "birth_date", date(2001, 3, 4), day(1)))
    yield (RuleException("x", "p", day(4), "UTC", "test", "Hypothesis",
                         "age", 99, day(2), day(4)),)
    yield (Retraction("drop", "p", day(5), "UTC", "audit", "Observed", "x"),)
    yield (Rule("v2", "*", day(6), "UTC", "spec", "Verified",
                "age", "completed_years", 2, day(3)),)


def affected(prefix, delta):
    # Reverse postings on potential reads (including absence), not just deps.
    # Only the fixed, short, high-budget UTC experiment is supported.
    if len(prefix) + len(delta) > 32:
        return set(GRID)
    targets = {r.rid: r for r in prefix}
    dirty = set()
    for change in delta:
        row = targets.get(change.target) if type(change) is Retraction else change
        if row is None or change.tz != "UTC" or row.tz != "UTC":
            return set(GRID)
        if type(row) is Rule:
            # Only a new version after the permanent v1. Withdrawals can
            # affect deps even before effective_from; never prune those.
            if (change is not row or row.attribute != "age"
                    or row.function != "completed_years" or row.version != 2):
                return set(GRID)
            # Even a not-yet-effective rule disables direct Fact fallback if
            # it is the first known live rule. Require the covering v1.
            removed = {r.target for r in prefix if type(r) is Retraction}
            if not any(type(r) is Rule and r.attribute == "age" and r.version == 1
                       and r.function == "completed_years" and r.tz == "UTC"
                       and r.status == "Verified" and r.rid not in removed
                       and r.effective_from <= day(1) and r.known_at <= row.known_at
                       for r in prefix):
                return set(GRID)
            candidates = (q for q in GRID if q.t_valid >= row.effective_from)
        elif ((type(row) is Fact and row.attribute == "birth_date")
              or (type(row) is RuleException and row.attribute == "age")):
            candidates = (q for q in BY_PERSON.get(row.entity, ())
                          if row.valid_from <= q.t_valid
                          and (row.valid_to is None or q.t_valid < row.valid_to))
        else:
            return set(GRID)
        dirty.update(q for q in candidates if q.t_known >= change.known_at)
    return dirty


BY_PERSON = {p: tuple(q for q in GRID if q.entity == p) for p in "pq"}


def read(view, snapshot, query):
    # An immutable log prefix serves as an in-process generation token.
    return view[1][query] if view[0] is snapshot else None


def run(check=None):
    store, prefix, cells = Store(), (), {}
    counts = []
    for delta in batches():
        old = (prefix, cells)
        for record in delta:
            store.append(record)
        dirty = affected(prefix, delta) if cells else set(GRID)
        prefix = tuple(store.log)
        cells = dict(cells)
        for q in GRID:
            if q in dirty:
                cells[q] = evaluate(store, q)
        # Independent full replay never uses the postings or the dirty set.
        reference = Store()
        for row in prefix:
            reference.append(row)
        expected = {q: evaluate(reference, q) for q in GRID}
        if check is not None:
            check(len(counts) + 1, dict(cells))
        if cells != expected:
            raise AssertionError("view mismatch")
        if old[1] and any(read(old, prefix, q) is not None for q in GRID):
            raise AssertionError("stale generation accepted")
        changed = sum(old[1].get(q) != expected[q] for q in GRID)
        values = sum(q not in old[1] or old[1][q].value != expected[q].value for q in GRID)
        counts.append((len(dirty), changed, values))
    return counts, cells


if __name__ == "__main__":
    print(json.dumps(run()[0]))
