"""Fixed local counter-skill evidence; not an executor or authorization layer."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re
from logistream.core import amc

CONTRACT="bounded-counter/increment/finite-v1"
VERIFIER="locally-labeled-counter/postcondition-v1"
OPERATION="one-step increment"


def _id(s):
    return type(s) is str and re.fullmatch("[a-zA-Z0-9._/-]{1,100}",s) is not None


def _key(value):
    body=json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode("ascii")
    return sha256(b"logistream/r04-dev-frozen-cohort/v1\0"+body).hexdigest()


@dataclass(frozen=True)
class Case:
    slot: str
    source: str
    family: str
    n: int
    limit: int
    expected: int | None


@dataclass(frozen=True)
class Frozen:
    package: str
    item: str
    analysis: str
    contract: str
    verifier: str
    groups: tuple
    cases: tuple
    heldout: tuple


@dataclass(frozen=True)
class Observation:
    cohort: str
    package: str
    item: str
    analysis: str
    contract: str
    verifier: str
    slot: str
    source: str
    group: str
    family: str
    n: int
    limit: int
    operation: str
    value: int


@dataclass(frozen=True)
class Assessment:
    rows: tuple
    comparisons: int


def _package(job,item_id):
    if (type(job) is not amc.Job or job.state is not amc.State.COMMITTED
            or job.verdict is not amc.Verdict.PASS or not _id(item_id)):
        raise ValueError("not a committed local AMC package")
    selected=[item for item in job.visible_items() if item.item_id==item_id]
    if (len(selected)!=1 or selected[0].tier is not amc.Tier.SKILL
            or selected[0].guarantee is not amc.Guarantee.APPROXIMATE
            or selected[0].epistemic!="Unknown"):
        raise ValueError("expected one approximate Unknown skill record")
    return job.candidate.digest(),selected[0]


def _pre(case):
    return case.family=="bounded-counter" and case.limit in (3,4) and 0<=case.n<case.limit


def _plan(job,config):
    if type(config) is not Frozen:
        raise ValueError("expected frozen local cohort")
    digest,item=_package(job,config.item)
    if (type(config.package) is not str or config.package!=digest or not _id(config.analysis)
            or type(config.contract) is not str or config.contract!=CONTRACT
            or type(config.verifier) is not str or config.verifier!=VERIFIER):
        raise ValueError("wrong local package/profile")
    if (type(config.groups) is not tuple or not 1<=len(config.groups)<=32
            or type(config.cases) is not tuple or not 1<=len(config.cases)<=16
            or type(config.heldout) is not tuple or not all(map(_id,config.heldout))
            or len(set(config.heldout))!=len(config.heldout)):
        raise ValueError("invalid frozen containers")
    groups={}
    for row in config.groups:
        if type(row) is not tuple or len(row)!=2 or not all(map(_id,row)) or row[0] in groups:
            raise ValueError("invalid trusted source/group mapping")
        groups[row[0]]=row[1]
    if not set(item.sources)<=groups.keys():
        raise ValueError("missing source group for native package")
    training={groups[source] for source in item.sources}
    slots={}
    for c in config.cases:
        if (type(c) is not Case or not all(map(_id,(c.slot,c.source,c.family)))
                or c.slot in slots or c.source not in groups or type(c.n) is not int
                or type(c.limit) is not int or (c.expected is not None and type(c.expected) is not int)):
            raise ValueError("invalid frozen case")
        if (c.expected != (c.n+1 if _pre(c) else None)):
            raise ValueError("inconsistent frozen postcondition")
        slots[c.slot]=c
    if not set(config.heldout)<=slots.keys() or any(
            groups[slots[slot].source] in training for slot in config.heldout):
        raise ValueError("invalid heldout slot/group overlap")
    return slots,groups,training,_key(asdict(config))


def cohort_key(job,config):
    """Stable spelling for the caller-owned fixed cohort, not a signature."""
    return _plan(job,config)[3]


def assess(job,config,observed):
    """Independent local loop. The immutable AMC job is read, never invoked."""
    slots,groups,training,key=_plan(job,config)
    if type(observed) is not tuple or len(observed)>len(slots):
        raise ValueError("invalid set of observations")
    receipts={}
    for r in observed:
        if (type(r) is not Observation or not all(map(_id,(r.cohort,r.package,r.item,r.analysis,
                r.contract,r.verifier,r.slot,r.source,r.group,r.family)))
                or type(r.operation) is not str or not r.operation
                or any(type(v) is not int for v in (r.n,r.limit,r.value))):
            raise ValueError("malformed observation")
        if r.slot not in slots or r.slot in receipts:
            raise ValueError("unexpected or duplicate slot")
        receipts[r.slot]=r
    result=[]
    count=0
    for c in config.cases:
        r=receipts.get(c.slot)
        group=groups[c.source]
        if group in training:
            status="UNKNOWN_TRAINING_FAMILY"
        elif c.slot not in config.heldout:
            status="UNKNOWN_NOT_HELDOUT"
        elif not _pre(c):
            status="NOT_APPLICABLE"
        elif r is None:
            status="UNKNOWN_NOT_OBSERVED"
        elif (r.cohort,r.package,r.item,r.analysis,r.contract,r.verifier,r.source,r.group,
              r.family,r.n,r.limit)!=(key,config.package,config.item,config.analysis,CONTRACT,VERIFIER,
                                      c.source,group,c.family,c.n,c.limit):
            status="UNKNOWN_EVIDENCE_BINDING"
        elif r.operation!=OPERATION:
            status="OBSERVED_OPERATION_MISMATCH"
        else:
            count+=1
            status="QUALIFIED_LOCAL_CASE" if r.value==c.expected else "FAIL_POSTCONDITION"
        result.append((c.slot,status))
    return Assessment(tuple(result),count)
