"""Reference only: confirmed synthetic date intervals with one subject."""
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Span:
    subject: str
    source: str
    record: str
    start: date
    end: date
    known_at: date
    confirmed: bool


def _id(value):
    return type(value) is str and bool(value)


def union_days(rows, subject, sources, valid_at, known_at):
    """Known, explicit half-open intervals; view cuts must already be trusted."""
    if type(valid_at) is not date or type(known_at) is not date:
        raise ValueError("date-only cuts required")
    if (not _id(subject) or type(sources) is not frozenset or not sources
            or not all(_id(source) for source in sources)):
        raise ValueError("nonempty subject and an explicit source set required")
    unique = {}
    for row in rows:
        if (type(row) is not Span or not all(_id(x) for x in (row.subject, row.source, row.record))
                or row.subject != subject or row.source not in sources or row.confirmed is not True
                or any(type(d) is not date for d in (row.start, row.end, row.known_at))
                or row.start >= row.end or row.known_at > known_at):
            raise ValueError("not a confirmed, visible, nonempty interval")
        key = (row.source, row.record)
        if key in unique and unique[key] != row:
            raise ValueError("conflicting records share one source identity")
        unique[key] = row

    contributing = [(r.start, min(r.end, valid_at), key)
                    for key, r in unique.items() if r.start < valid_at]
    merged = []
    for start, end, _ in sorted(contributing):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return (sum((b - a).days for a, b in merged), tuple(merged),
            tuple(sorted(key for _, _, key in contributing)))
