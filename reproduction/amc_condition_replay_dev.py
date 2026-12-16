"""#96: opt-in local replay for bounded conditioned observation candidates.

Use a caller-owned gkr_replay pin from an otherwise quiescent in-memory
Store. No publish, persistent receipt, authentication or trust promotion.
"""
from dataclasses import asdict, dataclass
from datetime import date
from enum import Enum
from hashlib import sha256
import json
from weakref import ReferenceType

from logistream.core import amc, gkr, gkr_replay


PROFILE = "amc-conditioned-observation/1"
MAX_ROWS, MAX_QUERIES, MAX_SCAN, MAX_TEXT = 16, 4, 32, 128
UTC = gkr.Context("UTC")


class Observation(Enum):
    NO_RESPONSE = ("NO_RESPONSE", "Observed")
    UNOBSERVED = ("UNOBSERVED", "Unknown")
    WITHDRAWN = (None, "Unknown")  # all eligible logged reports withdrawn, not a fact about the world


@dataclass(frozen=True)
class Origin:
    position: int                 # one-based position in the pinned log
    rid: str
    digest: str                   # identity check, not a signature


@dataclass(frozen=True)
class Row:
    item_id: str
    query: gkr.Query
    observation: Observation
    origins: tuple


@dataclass(frozen=True)
class Claims:
    snapshot: gkr_replay.Snapshot
    candidate_digest: str
    history_digest: str
    rows: tuple


@dataclass(frozen=True)
class Assessment:
    verdict: amc.Verdict
    reason: str


MATCH = Assessment(amc.Verdict.PASS, "fixed queries and origins match")
MISMATCH = Assessment(amc.Verdict.REJECT, "candidate or claims differ")
HISTORY_UNKNOWN = Assessment(amc.Verdict.UNKNOWN, "trusted history unavailable or stale")
SCOPE_UNKNOWN = Assessment(amc.Verdict.UNKNOWN, "outside the bounded observation profile")
REPLAY_UNKNOWN = Assessment(amc.Verdict.UNKNOWN, "bounded replay inconclusive")


def _short(value):
    # ASCII JSON escapes a supplementary character and its two surrogate
    # code points identically. Only admit scalar text before fingerprinting.
    return (type(value) is str and 0 < len(value) <= MAX_TEXT
            and not any(0xD800 <= ord(c) <= 0xDFFF for c in value))


def _observation(row):
    if row.kind == "DynamicObservation" and type(row.value) is str:
        for state in (Observation.NO_RESPONSE, Observation.UNOBSERVED):
            if (row.value, row.status) == state.value:
                return state
    return None


def _profile_record(row):
    if type(row) not in (gkr.Fact, gkr.Retraction) or row.tz != UTC.tz:
        return False
    if not all(_short(s) for s in (row.rid, row.entity, row.evidence, row.status)):
        return False
    if type(row) is gkr.Fact:
        return _observation(row) is not None
    return row.status == "Observed" and _short(row.target)


def origin(position, record):
    """Local typed-content fingerprint paired with its one-based log position."""
    if type(position) is not int or not 1 <= position <= MAX_ROWS or not _profile_record(record):
        raise ValueError("outside the dev origin profile")
    data = json.dumps((PROFILE, type(record).__name__, asdict(record)),
                      sort_keys=True, separators=(",", ":"), default=date.isoformat)
    return Origin(position, record.rid, sha256(data.encode("ascii")).hexdigest())


def history_digest(origins):
    """Commit to every ordered origin, including inactive and unqueried rows."""
    data = json.dumps((PROFILE, tuple((o.position, o.rid, o.digest) for o in origins)),
                      separators=(",", ":"))
    return sha256(data.encode("ascii")).hexdigest()


def _query(q):
    return type(q) is gkr.Query and q.context == UTC and _short(q.entity)


def _expected(raw, query):
    """A separate bounded scan. Ignore later knowledge and out-of-window facts."""
    visible = tuple(r for r in raw if r.known_at <= query.t_known)
    seen, active = set(), set()
    for r in visible:
        if (type(r) is not gkr.Fact or r.entity != query.entity or r.attribute != query.attribute
                or not (r.valid_from <= query.t_valid
                        and (r.valid_to is None or query.t_valid < r.valid_to))):
            continue
        controls = {w.rid for w in visible if type(w) is gkr.Retraction and w.target == r.rid}
        seen.update(controls or {r.rid})
        if not controls:
            active.add(_observation(r))
    if not seen or len(active) > 1:
        return None  # no eligible record ever seen here, or conflicting active records
    return (next(iter(active)) if active else Observation.WITHDRAWN), seen


def _matches(bound, state, ids):
    # Under this profile, the sole expected UNKNOWN is a fully witnessed
    # withdrawal. An incomplete/budget-stopped replay cannot supply every ID.
    result = bound.result
    status, kind = ((gkr.UNKNOWN, "Derived") if state is Observation.WITHDRAWN
                    else (gkr.VALUE, "DynamicObservation"))
    return (result.status == status and result.kind == kind
            and (result.value, result.trust) == state.value
            and not (result.rule or result.assumptions)
            and len(result.deps) == len(ids) and set(result.deps) == ids)


def check(store, snapshot, queries, scan_budget, job, claims):
    """Re-evaluate *all* caller-selected queries; return no publish capability.

    The scan budget is per GKR query, not the cost of copying or this gate.
    The Python callers, pinned history and fixed function table are trusted.
    The claims are data exchanged within this narrow local dev boundary.
    """
    if type(store) is not gkr.Store or type(store.log) is not list:
        return HISTORY_UNKNOWN
    if (len(store.log) > MAX_ROWS or type(queries) is not tuple
            or not 1 <= len(queries) <= MAX_QUERIES or not all(_query(q) for q in queries)
            or len(set(queries)) != len(queries)
            or type(scan_budget) is not int or not 0 <= scan_budget <= MAX_SCAN):
        return SCOPE_UNKNOWN
    raw = tuple(store.log)
    if not all(_profile_record(r) for r in raw):
        return SCOPE_UNKNOWN
    pinned = gkr_replay.pin(store)
    if (pinned is None or type(snapshot) is not gkr_replay.Snapshot
            or type(snapshot.owner) is not ReferenceType or snapshot.owner() is not store
            or pinned.contents != snapshot.contents):
        return HISTORY_UNKNOWN
    lookup = {r.rid: origin(n, r) for n, r in enumerate(raw, 1)}
    base = amc.BaseSnapshot.of(lookup, len(raw))
    if (type(job) is not amc.Job or job.state is not amc.State.VALIDATED or job.base != base
            or job.manifest.operation != "equivalence-transform"
            or job.candidate.retires or len(job.candidate.items) != len(queries)):
        return MISMATCH
    items = {i.item_id: i for i in job.candidate.items}
    if (any(not _short(i.item_id) or i.rationale != PROFILE
            or i.guarantee is not amc.Guarantee.EQUIVALENCE or i.epistemic != "Unknown"
            or len(i.sources) > MAX_ROWS or not all(s in lookup for s in i.sources)
            for i in items.values())
            or type(claims) is not Claims or claims.snapshot is not snapshot
            or type(claims.candidate_digest) is not str
            or claims.candidate_digest != job.candidate.digest()
            or type(claims.history_digest) is not str
            or claims.history_digest != history_digest(lookup.values())
            or type(claims.rows) is not tuple or len(claims.rows) != len(queries)):
        return MISMATCH
    received, item_ids = {}, set()
    for row in claims.rows:
        if (type(row) is not Row or not _query(row.query) or row.query in received
                or not _short(row.item_id) or row.item_id not in items or row.item_id in item_ids
                or type(row.observation) is not Observation or type(row.origins) is not tuple
                or not 1 <= len(row.origins) <= MAX_ROWS
                or not all(type(o) is Origin and type(o.position) is int and _short(o.rid)
                           and type(o.digest) is str and len(o.digest) == 64 for o in row.origins)):
            return MISMATCH
        received[row.query] = row
        item_ids.add(row.item_id)
    if set(received) != set(queries):
        return MISMATCH

    expected = tuple(_expected(raw, q) for q in queries)
    if any(row is None for row in expected):
        return SCOPE_UNKNOWN  # no unsupported absence/conflict claim becomes a withdrawal
    different = False
    for query, (state, ids) in zip(queries, expected, strict=True):
        bound = gkr_replay.bind(store, snapshot, query, scan_budget)
        if bound is None:
            return HISTORY_UNKNOWN
        if not _matches(bound, state, ids):
            return REPLAY_UNKNOWN
        row = received[query]
        if (row.observation is not state or set(items[row.item_id].sources) != ids
                or len(row.origins) != len(ids)
                or set(row.origins) != {lookup[rid] for rid in ids}):
            different = True
    return MISMATCH if different else MATCH
