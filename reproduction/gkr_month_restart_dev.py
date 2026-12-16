"""#87: process-boundary control for one synthetic four-record correction.

Not a storage format. The caller pins both the bytes and the two commit
ends. No answers, snapshots, indexes or cached reads cross the boundary.
"""
from dataclasses import asdict
from datetime import date
from hashlib import sha256
import json
import sys

from logistream.core import gkr as g, gkr_month_age as month, gkr_replay as local
from reproduction.gkr_process_restore_dev import _batches

_TYPES = (g.Rule, g.Fact, g.Retraction, g.Fact)
_ENDS = (2, 4)


def _date(value):
    if type(value) is not date:
        raise ValueError("expected date")
    return {"date": value.isoformat()}


def encode(rows):
    """Only the published rule, month, withdrawal and day record shape."""
    if tuple(map(type, rows)) != _TYPES or tuple(row.rid for row in rows) != ("r", "m", "u", "d"):
        raise ValueError("expected ordered correction rows")
    rule, old, withdrawal, new = rows
    if (old.attribute != "birth_month" or new.attribute != "birth_date"
            or type(new.value) is not date or withdrawal.target != old.rid
            or rule.attribute != "age" or rule.function != "completed_years"):
        raise ValueError("unexpected source fields")
    ym = old.value
    if type(ym) is not tuple or len(ym) != 2 or any(type(x) is not int for x in ym):
        raise ValueError("expected an integer year-month pair")
    date(*ym, 1)
    fields = [asdict(row) for row in rows]
    fields[1]["value"] = {"birth_month": ym}
    return json.dumps(fields, default=_date, sort_keys=True, allow_nan=False,
                      separators=(",", ":")).encode("ascii")


def _restore_types(obj):
    if obj.keys() == {"date"}:
        return date.fromisoformat(obj["date"])
    if obj.keys() == {"birth_month"} and type(obj["birth_month"]) is list:
        return tuple(obj["birth_month"])
    return obj


def restore(raw, digest, ends, selected):
    if (type(raw) is not bytes or len(raw) > 4096 or type(digest) is not str
            or sha256(raw).hexdigest() != digest or type(ends) is not tuple or ends != _ENDS):
        raise ValueError("source or commit boundaries differ")
    try:
        fields = json.loads(raw, object_hook=_restore_types)
        if type(fields) is not list:
            raise ValueError("expected source rows")
        rows = tuple(cls(**row) for cls, row in zip(_TYPES, fields, strict=True))
        if encode(rows) != raw:
            raise ValueError("noncanonical source")
    except (TypeError, OverflowError, RecursionError) as error:
        raise ValueError("invalid source fields") from error
    # The caller selected a commit in one complete archive, not arbitrary
    # prefix bytes. Verify every batch against the actual Store contract.
    # Selection must not bypass chronological and retraction validation.
    if type(selected) is not int or selected not in ends:
        raise ValueError("expected a committed archive cut")
    batches = _batches(raw, rows, (digest, ends, ends[-1]))
    checked = g.Store()
    for batch in batches:
        for row in batch:
            checked.append(row)
    if local._key(tuple(checked.log)) != local._key(rows):
        raise ValueError("validated archive differs")

    # Discard all derived validation state, including the suffix index.
    # The recipient only rebuilds the selected prefix; no answers/pins
    # from the validation Store enter the selected history.
    store = g.Store()
    for row in rows[:selected]:
        store.append(row)
    if local._key(tuple(store.log)) != local._key(rows[:selected]):
        raise ValueError("restored prefix differs")
    return store


def report(store):
    """Rebind against the fresh Store. Evidence contains the actual source rows."""
    snap = local.pin(store)
    cells = []
    for known in (date(2026, 12, 1), date(2026, 12, 2)):
        for day in (19, 20, 31):
            query = g.Query("p", "age", date(2026, 12, day), known, g.Context("UTC"))
            item = month.bind_month_age_v1(store, snap, query, 100)
            if item is None:
                raise ValueError("unbound query")
            result = month.replay_month_age_v1(store, snap, query, 100, item)
            if result is None or result != month.evaluate_month_age_v1(store, query, 100):
                raise ValueError("replay mismatch")
            cells.append(dict(valid=day, known=known.day, precision=item.precision,
                              status=result.status, value=result.value, trust=result.trust,
                              rule=result.rule, deps=result.deps,
                              origins=[row.evidence for row in item.inputs]))
    return dict(ids=[row.rid for row in store.log], cells=cells)


if __name__ == "__main__":
    digest, boundaries, selected = sys.argv[1:]
    raw = sys.stdin.buffer.read(4097)
    source = restore(raw, digest, tuple(json.loads(boundaries)), json.loads(selected))
    print(json.dumps(report(source), sort_keys=True))
