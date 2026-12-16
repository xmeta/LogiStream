"""Local #96 preflight for one typed Gregorian age exception, not publication."""
from dataclasses import dataclass, replace
from datetime import date, timedelta
from enum import Enum
from weakref import ReferenceType

from logistream.core import gkr, gkr_replay

DAY = timedelta(days=1)
VERSION = "amc-age-exception-interval/1"
MAX_DAYS = 14
MAX_FRAGMENTS = 28
MAX_QUERIES = 32


@dataclass(frozen=True)
class Plan:
    version: str
    snapshot: gkr_replay.Snapshot
    phase: int
    rule: gkr.Rule
    birth: gkr.Fact
    exception: gkr.RuleException
    withdrawal: gkr.Retraction | None
    fragments: tuple


class Status(Enum):
    PASS = "pass"
    REJECT = "reject"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Verdict:
    status: Status
    compared: int
    denominator: int
    differences: tuple = ()


@dataclass(frozen=True)
class RepeatVerdict:
    status: Status
    first: Verdict
    second: Verdict


def _current(store, snap):
    if (type(store) is not gkr.Store or type(snap) is not gkr_replay.Snapshot
            or type(snap.owner) is not ReferenceType or snap.owner() is not store):
        return False
    fresh = gkr_replay.pin(store)
    return fresh is not None and snap.contents == fresh.contents


def _rows(raw):
    t = tuple(map(type, raw))
    if t not in ((gkr.Rule, gkr.Fact, gkr.RuleException),
                 (gkr.Rule, gkr.Fact, gkr.RuleException, gkr.Retraction)):
        raise ValueError("outside fixed profile")
    r,b,x,*wd = raw
    w = wd[0] if wd else None
    if (r.attribute != "age" or r.function != "completed_years"
            or b.attribute != "birth_date" or b.entity != x.entity
            or b.kind != "BaseHistorical" or type(b.value) is not date
            or x.attribute != "age" or type(x.value) is not int
            or x.valid_from >= x.valid_to or (x.valid_to-x.valid_from).days > MAX_DAYS
            or any(row.tz != "UTC" for row in raw)
            or (w is not None and (w.target != x.rid or w.entity != x.entity or w.status != "Observed"))):
        raise ValueError("outside fixed profile")
    return r,b,x,w


def first(store, snap):
    """C1 replaces one valid interval with its equivalent daily disjoint cover."""
    if not _current(store, snap):
        raise ValueError("pinned raw store no longer current")
    r,b,x,w = _rows(tuple(store.log))
    days = (x.valid_to-x.valid_from).days
    parts = tuple((x.valid_from+i*DAY, x.valid_from+(i+1)*DAY) for i in range(days))
    # Header interval is only a placeholder in the derived format; the
    # fragments exclusively determine the reconstructed applicability interval.
    header = replace(x, valid_from=date.min, valid_to=date.min+DAY)
    return Plan(VERSION, snap, 1, r,b,header,w,parts)


def _normalize(parts):
    """Order independent, exact disjoint half-open interval (no overlaps or gaps)."""
    if type(parts) is not tuple or not 1 <= len(parts) <= MAX_FRAGMENTS:
        raise ValueError("outside fragment bound")
    if any(type(pair) is not tuple or len(pair) != 2
           or any(type(v) is not date for v in pair) or pair[0] >= pair[1] for pair in parts):
        raise ValueError("invalid fragment")
    ordered = sorted(parts)
    if any(l[1] != r[0] for l,r in zip(ordered, ordered[1:])):
        raise ValueError("gapped or overlapping interval")
    start, end = ordered[0][0], ordered[-1][1]
    if (end-start).days > MAX_DAYS:
        raise ValueError("interval beyond profile")
    return start,end


def second(plan):
    """C2 uses only C1 fragments in this implementation; not process isolation."""
    if type(plan) is not Plan or plan.version != VERSION or type(plan.phase) is not int or plan.phase != 1:
        raise ValueError("expected a first-stage plan")
    return replace(plan,phase=2,fragments=(_normalize(plan.fragments),))


def _materialize(plan):
    start,end = _normalize(plan.fragments)
    x = replace(plan.exception, valid_from=start, valid_to=end)
    r,b,x,w = _rows((plan.rule,plan.birth,x) + (() if plan.withdrawal is None else (plan.withdrawal,)))
    out = gkr.Store()
    for row in (r,b,x) + (() if w is None else (w,)):
        out.append(row)
    return out, (start,end)


def _check_stage(source, snap, queries, budget, plan, phase):
    """One internal comparison; a passing stage alone is not a repeat verdict."""
    n = len(queries) if type(queries) is tuple else 0
    if (not 1 <= n <= MAX_QUERIES or any(type(q) is not gkr.Query or q.context != gkr.Context("UTC")
            for q in queries) or len(set(queries)) != n or type(budget) is not int or not 1 <= budget <= 100):
        return Verdict(Status.UNKNOWN,0,n)
    if not _current(source,snap) or type(plan) is not Plan or plan.snapshot is not snap or plan.version != VERSION:
        return Verdict(Status.UNKNOWN,0,n)
    try:
        r,original_birth,x,w = _rows(tuple(source.log))
        if any((q.entity,q.attribute) != (x.entity,"age") for q in queries):
            return Verdict(Status.UNKNOWN,0,n)
    except (ValueError, TypeError, OverflowError):
        return Verdict(Status.UNKNOWN,0,n)
    if (type(plan.phase) is not int or plan.phase != phase
            or (phase == 2 and (type(plan.fragments) is not tuple or len(plan.fragments) != 1))):
        return Verdict(Status.REJECT,0,n,("phase",))
    try:
        candidate, bounds = _materialize(plan)
    except (ValueError, TypeError, OverflowError):
        return Verdict(Status.REJECT,0,n,("malformed derived interval or record",))
    derived_pin = gkr_replay.pin(candidate)
    issues = [] if bounds == (x.valid_from,x.valid_to) else ["interval"]
    # Scope/trust/provenance must also survive when no requested day uses one
    # field. Interval presentation is deliberately excluded from this comparison.
    fields = lambda row: (row.rid, row.entity, row.known_at, row.tz, row.evidence,
                          row.status, row.attribute, row.value)
    for label,a,b in (("rule",r,plan.rule),("birth",original_birth,plan.birth),
                      ("exception",fields(x),fields(plan.exception)),
                      ("withdrawal",w,plan.withdrawal)):
        if a != b:
            issues.append(label)
    unknown = False
    compared = 0
    for q in queries:
        a,b = (gkr_replay.bind(source,snap,q,budget),gkr_replay.bind(candidate,derived_pin,q,budget))
        if any(receipt is None or receipt.result.status == gkr.UNKNOWN
               for receipt in (a,b)):
            unknown = True
            continue
        compared += 1
        if (a.result,a.inputs) != (b.result,b.inputs):
            issues.append(q)
    status = Status.REJECT if issues else Status.UNKNOWN if unknown else Status.PASS
    return Verdict(status,compared,n,tuple(issues))


def check(source, snap, queries, budget, first_plan):
    """The sole repeat verdict: compare C1 then internally run and compare C2."""
    c1 = _check_stage(source, snap, queries, budget, first_plan, phase=1)
    if c1.status is not Status.PASS:
        return RepeatVerdict(c1.status, c1, Verdict(Status.UNKNOWN, 0, c1.denominator,
                                                   ("second not run",)))
    try:
        generated = second(first_plan)
    except (TypeError, ValueError, OverflowError):
        c2 = Verdict(Status.UNKNOWN, 0, c1.denominator, ("second generation failed",))
    else:
        c2 = _check_stage(source, snap, queries, budget, generated, phase=2)
    return RepeatVerdict(c2.status, c1, c2)
