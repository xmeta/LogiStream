"""One explicit, read-only batch over the existing synthetic #98 audit."""
from dataclasses import dataclass
from datetime import date

from logistream.core.gkr import Query
from logistream.core.gkr_replay import Snapshot
from reproduction.amc_report_audit_dev import Audit, audit


MAX_QUERIES = 32


@dataclass(frozen=True)
class Entry:
    query_id: str
    status: str
    evidence: Audit | None


@dataclass(frozen=True)
class Cycle:
    snapshot: Snapshot
    known: date
    entries: tuple[Entry, ...]


def audit_cycle(store, snapshot, known, requests):
    """Run one ordered batch; raise ValueError before auditing a malformed batch."""
    if type(snapshot) is not Snapshot or type(known) is not date:
        raise ValueError("expected one snapshot and one knowledge date")
    if type(requests) is not tuple or not 1 <= len(requests) <= MAX_QUERIES:
        raise ValueError("expected one to thirty-two audit requests")

    ids = set()
    for request in requests:
        if type(request) is not tuple or len(request) != 2:
            raise ValueError("expected (query ID, Query) pairs")
        query_id, query = request
        if (type(query_id) is not str or not 1 <= len(query_id) <= 64
                or query_id != query_id.strip() or query_id in ids):
            raise ValueError("expected distinct nonblank query IDs")
        if type(query) is not Query or query.t_known != known:
            raise ValueError("every query must use the batch knowledge date")
        ids.add(query_id)

    entries = []
    for query_id, query in requests:
        receipt = audit(store, snapshot, query)
        if receipt is None:
            status = "UNSUPPORTED_OR_STALE"
        elif receipt.conflict:
            status = "CONFLICT"
        elif not receipt.reports:
            status = "UNKNOWN_NO_REPORTS"
        elif receipt.unresolved:
            status = "UNKNOWN_UNRESOLVED"
        else:
            status = "NO_CONFLICT_OBSERVED"
        entries.append(Entry(query_id, status, receipt))
    return Cycle(snapshot, known, tuple(entries))
