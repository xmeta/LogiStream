"""Fixed synthetic #87 clock/correction replay; not a storage or trust service."""
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone

from logistream.core import gkr as g, gkr_month_age as month, gkr_replay as local
from logistream.core.gkr_clock import query_at_utc_v1
from reproduction.gkr_month_restart_dev import restore

@dataclass(frozen=True)
class Clock:
    version: str
    switch_utc: datetime
    before_minutes: int
    after_minutes: int


@dataclass(frozen=True)
class Request:
    clock: Clock  # Expected full rule content supplied by trusted caller.
    valid_utc: datetime
    known_through: date
    archive_digest: str
    commit_end: int


@dataclass(frozen=True)
class Bound:
    request: Request
    query: g.Query
    result: g.Result
    inputs: tuple
    precision: str


def _utc(t):
    return type(t) is datetime and t.tzinfo is timezone.utc and t.fold == 0


def _request_key(request):
    if type(request) is not Request or type(request.clock) is not Clock:
        raise ValueError("expected pinned clock request")
    c, t = request.clock, request.valid_utc
    if (type(c.version) is not str or not c.version or not c.version.isascii()
            or len(c.version) > 32 or not _utc(t) or not _utc(c.switch_utc)
            or type(request.known_through) is not date or type(request.commit_end) is not int
            or type(request.archive_digest) is not str
            or len(request.archive_digest) != 64
            or any(x not in "0123456789abcdef" for x in request.archive_digest)
            or any(type(n) is not int or not -840 <= n <= 840
                   for n in (c.before_minutes, c.after_minutes))):
        raise ValueError("invalid scope or clock")
    # Include the supplied transition and both offsets, not just the version label.
    return (c.version, c.switch_utc.isoformat(), c.before_minutes, c.after_minutes,
            t.isoformat(), request.known_through, request.archive_digest,
            request.commit_end)


def bind(raw, request, clock):
    """Restore the authoritative cut, then independently derive the local query."""
    try:
        expected = _request_key(request)
        if _request_key(replace(request, clock=clock)) != expected:
            return None
        offsets = (clock.before_minutes, clock.after_minutes)
        offset = offsets[request.valid_utc >= clock.switch_utc]
        hours, minutes = divmod(abs(offset), 60)
        tz = f"UTC{'+' if offset >= 0 else '-'}{hours:02}:{minutes:02}"
        query = query_at_utc_v1("p", "age", valid_utc=request.valid_utc,
                                known_through=request.known_through, context=g.Context(tz))
        # The synthetic archive uses one exact UTC record-scope label;
        # its label does not identify or select the conversion table.
        query = replace(query, context=g.Context("UTC"))
        store = restore(raw, request.archive_digest, (2, 4), request.commit_end)
        pin = local.pin(store)
        answer = month.bind_month_age_v1(store, pin, query, 100)
        if answer is None or month.replay_month_age_v1(store, pin, query, 100, answer) is None:
            return None
        return Bound(request, answer.query, answer.result, answer.inputs, answer.precision)
    except (TypeError, ValueError, OverflowError):
        return None


def _result_key(binding):
    return local._key((binding.query, binding.result, binding.precision)), local._key(binding.inputs)


def recheck(raw, request, clock, candidate):
    """Return the fresh binding only; no old pin, source, or answer is reused."""
    if type(candidate) is not Bound:
        return None
    fresh = bind(raw, request, clock)
    if fresh is None:
        return None
    try:
        if (_request_key(candidate.request) != _request_key(request)
                or _result_key(candidate) != _result_key(fresh)):
            return None
    except (TypeError, ValueError, OverflowError, AttributeError):
        return None
    return fresh
