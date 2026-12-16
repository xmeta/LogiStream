"""AMC (#94): consolidation job contract. Reference only, stdlib, deterministic.

This module fixes what a consolidation job is bound to and which state changes
are legal. It does not compress, summarise or publish anything: atomic publish
and rollback belong to #99, semantic checks of transforms to #96, and promotion
to confirmed knowledge only to the trust path of #71-#73. No item produced here
is ever certain; see docs/amc-consolidation.md.
"""
from dataclasses import dataclass, fields, replace
from enum import Enum
from hashlib import sha256
import json
import re

SCHEMA_VERSION = "amc-job/2"
HEX64 = re.compile("[0-9a-f]{64}")
NAME = re.compile("[a-z0-9][a-z0-9._-]{0,63}")
_SURROGATE = re.compile(r"[\ud800-\udfff]")
INT_MAX = 2**63 - 1
MAX_ITEMS = 4096
MAX_SOURCES = 256


def _canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def _hash(data):
    return sha256(_canonical(data).encode()).hexdigest()


class Tier(Enum):
    RAW = "raw"
    STRUCTURED = "structured"
    WORKING = "working"
    SKILL = "skill"


class Guarantee(Enum):
    """Ordered from strongest to weakest. An item may not claim more than its operation."""
    LOSSLESS = 4      # bytes/records reconstructible exactly from the item
    EQUIVALENCE = 3   # logically equivalent under a named theory, checked by #96
    REGENERABLE = 2   # derived cache (e.g. an index): no reconstruction claim,
                      # discardable, rebuilt from the cited sources
    APPROXIMATE = 1   # information may be lost; never exact, never certain


@dataclass(frozen=True)
class OperationKind:
    """`preconditions` are declarative labels for the operator and the #96/#99
    checkers. This module records them but does not check them."""
    name: str
    guarantee: Guarantee
    output_tier: Tier
    preconditions: tuple
    loss: str
    may_promote: bool = False

    def __post_init__(self):
        if self.may_promote is not False:
            raise ValueError("promotion only via the external trust path (#71-#73)")
        if self.output_tier is Tier.RAW:
            raise ValueError("consolidation never writes raw records")


OPERATIONS = {op.name: op for op in (
    OperationKind("lossless-compression", Guarantee.LOSSLESS, Tier.STRUCTURED,
                  ("decoder version pinned", "round-trip hash check"), "none"),
    OperationKind("dedup", Guarantee.LOSSLESS, Tier.STRUCTURED,
                  ("content hash equality", "all source ids kept"), "none; duplicates stay addressable"),
    OperationKind("equivalence-transform", Guarantee.EQUIVALENCE, Tier.STRUCTURED,
                  ("theory id pinned", "equivalence checked by #96"), "surface form only"),
    OperationKind("gkr-rule-discovery", Guarantee.APPROXIMATE, Tier.SKILL,
                  ("rule versioned (#86)", "exceptions kept"), "rule may not generalise"),
    OperationKind("approximate-summary", Guarantee.APPROXIMATE, Tier.STRUCTURED,
                  ("sources kept",), "details may be dropped"),
    OperationKind("pgem-reevaluation", Guarantee.APPROXIMATE, Tier.STRUCTURED,
                  ("trust contract #71",), "re-evaluated status is a proposal only"),
    OperationKind("index", Guarantee.REGENERABLE, Tier.WORKING,
                  ("rebuildable from sources",), "none claimed; derived and discardable"),
    OperationKind("skill-extraction", Guarantee.APPROXIMATE, Tier.SKILL,
                  ("applicability conditions recorded",), "procedure may not transfer"),
    OperationKind("neural-replay", Guarantee.APPROXIMATE, Tier.SKILL,
                  ("model version pinned", "replay set ids recorded"), "weights change; forgetting possible"),
    OperationKind("precompute", Guarantee.APPROXIMATE, Tier.WORKING,
                  ("query snapshot pinned",), "stale once the base moves"),
)}

# Periodic and event triggers only. Safety revocation (retraction, expiry,
# ACL change) is immediate and goes through #74/#90, never through a job.
TRIGGERS = ("periodic-light", "periodic-short", "periodic-long", "volume",
            "contradiction", "repeated-query", "failure", "idle-resources")
# Variant names of `Confidence` in rust/semantic-kernel/src/epistemic.rs (#71).
# Consolidation output may only carry the uncertain ones; Axiomatic/Proven are
# produced solely by the #71 kernel.
EPISTEMIC = ("Probabilistic", "Unknown")


class Verdict(Enum):
    """AMC-local validation result label. Not a trust state of #71."""
    PASS = "pass"
    REJECT = "reject"
    UNKNOWN = "unknown"   # not decided (budget exhausted, base mismatch, ...)


def _int(value, name, low=0):
    if type(value) is not int or not low <= value <= INT_MAX:
        raise ValueError("invalid " + name)


def _name(value, what):
    if type(value) is not str or not NAME.fullmatch(value):
        raise ValueError("invalid " + what)


def _hex(value, what):
    if type(value) is not str or not HEX64.fullmatch(value):
        raise ValueError("invalid " + what)


def _valid_text(value):
    """Canonical commitments take nonempty strings of Unicode scalar values."""
    return type(value) is str and bool(value) and _SURROGATE.search(value) is None


def _ids(value, what, limit):
    if (type(value) is not tuple or len(value) > limit or
            not all(map(_valid_text, value)) or len(set(value)) != len(value)):
        raise ValueError("invalid " + what)


@dataclass(frozen=True)
class Usage:
    steps: int
    bytes: int
    items: int

    def __post_init__(self):
        for f in fields(self):
            _int(getattr(self, f.name), f.name)

    def __add__(self, other):
        if type(other) is not Usage:
            return NotImplemented
        return Usage(*(min(getattr(self, f.name) + getattr(other, f.name), INT_MAX)
                       for f in fields(self)))

    def as_dict(self):
        return {f.name: getattr(self, f.name) for f in fields(self)}


ZERO = Usage(0, 0, 0)


@dataclass(frozen=True)
class Budget:
    """Caps the job's total charged usage: operator, candidate, scratch space
    and the validation cost passed to `Job.validate`."""
    max_steps: int
    max_bytes: int
    max_items: int

    def __post_init__(self):
        for f in fields(self):
            _int(getattr(self, f.name), f.name, 1)
        if self.max_items > MAX_ITEMS:
            raise ValueError("invalid max_items")

    def admits(self, usage, extra=ZERO):
        """Compare two unsummed charges exactly. Usage.__add__ saturates for reporting."""
        return (type(usage) is Usage and type(extra) is Usage and
                usage.steps + extra.steps <= self.max_steps and
                usage.bytes + extra.bytes <= self.max_bytes and
                usage.items + extra.items <= self.max_items)


@dataclass(frozen=True)
class JobManifest:
    job_id: str
    snapshot_id: str
    source_watermark: int
    policy_version: str
    operator_version: str
    operation: str
    trigger: str
    seed: int
    budget: Budget
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self):
        _name(self.job_id, "job_id")
        _hex(self.snapshot_id, "snapshot_id")
        _int(self.source_watermark, "source_watermark")
        _name(self.policy_version, "policy_version")
        _name(self.operator_version, "operator_version")
        if self.operation not in OPERATIONS:
            raise ValueError("unknown operation")
        if self.trigger not in TRIGGERS:
            raise ValueError("unknown trigger; revocation is not a consolidation trigger")
        _int(self.seed, "seed")
        if type(self.budget) is not Budget:
            raise ValueError("invalid budget")
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError("unsupported schema_version")

    def canonical(self):
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        data["budget"] = {f.name: getattr(self.budget, f.name) for f in fields(Budget)}
        return _canonical(data)

    def digest(self):
        return sha256(self.canonical().encode()).hexdigest()


def base_commitment(raw_ids, watermark):
    """snapshot_id of a base: canonical SHA-256 over the raw ids and watermark."""
    ids = list(raw_ids)
    if not all(map(_valid_text, ids)):
        raise ValueError("invalid raw_ids")
    ids.sort()
    return _hash({"raw_ids": ids, "watermark": watermark})


@dataclass(frozen=True)
class BaseSnapshot:
    """What the job pinned. The caller derives raw_ids from the history store
    (#35); snapshot_id must be their commitment, so a manifest's snapshot_id
    fixes exactly one set of raw ids."""
    snapshot_id: str
    watermark: int
    raw_ids: frozenset

    def __post_init__(self):
        _hex(self.snapshot_id, "snapshot_id")
        _int(self.watermark, "watermark")
        if type(self.raw_ids) is not frozenset:
            raise ValueError("invalid raw_ids")
        if self.snapshot_id != base_commitment(self.raw_ids, self.watermark):
            raise ValueError("snapshot_id does not commit to raw_ids and watermark")

    @classmethod
    def of(cls, raw_ids, watermark):
        raw_ids = frozenset(raw_ids)
        return cls(base_commitment(raw_ids, watermark), watermark, raw_ids)


@dataclass(frozen=True)
class DerivedItem:
    item_id: str
    tier: Tier
    sources: tuple          # transform mapping: raw ids this item is derived from
    guarantee: Guarantee
    rationale: str          # evidence / proof reference for the transform
    epistemic: str = "Unknown"

    def __post_init__(self):
        if not _valid_text(self.item_id):
            raise ValueError("invalid item_id")
        if type(self.tier) is not Tier or self.tier is Tier.RAW:
            raise ValueError("derived items cannot be raw")
        if (type(self.sources) is not tuple or not 0 < len(self.sources) <= MAX_SOURCES or
                not all(map(_valid_text, self.sources)) or
                len(set(self.sources)) != len(self.sources)):
            raise ValueError("every derived item cites distinct raw sources")
        if type(self.guarantee) is not Guarantee:
            raise ValueError("invalid guarantee")
        if not _valid_text(self.rationale):
            raise ValueError("every derived item records a rationale")
        if self.epistemic not in EPISTEMIC:
            raise ValueError("consolidation cannot produce a certain state")

    def as_dict(self):
        return {"item_id": self.item_id, "tier": self.tier.value, "sources": list(self.sources),
                "guarantee": self.guarantee.name, "rationale": self.rationale,
                "epistemic": self.epistemic}


@dataclass(frozen=True)
class Candidate:
    """Candidate snapshot. `retires` lists derived item ids it supersedes
    (the diff is `items` added, `retires` removed); raw ids are never retired."""
    manifest_digest: str
    items: tuple
    retires: tuple = ()

    def __post_init__(self):
        _hex(self.manifest_digest, "manifest_digest")
        if (type(self.items) is not tuple or len(self.items) > MAX_ITEMS or
                not all(type(i) is DerivedItem for i in self.items)):
            raise ValueError("invalid items")
        if len({i.item_id for i in self.items}) != len(self.items):
            raise ValueError("duplicate item_id")
        _ids(self.retires, "retires", MAX_ITEMS)

    def canonical(self):
        return _canonical({"manifest_digest": self.manifest_digest,
                           "items": [i.as_dict() for i in self.items],
                           "retires": list(self.retires)})

    def digest(self):
        """Content digest; binds the manifest digest too. The #99 publish
        receipt must report this value."""
        return sha256(self.canonical().encode()).hexdigest()


class State(Enum):
    PROPOSED = "Proposed"
    RUNNING = "Running"
    STAGED = "Staged"
    VALIDATED = "Validated"
    COMMITTED = "Committed"
    REJECTED = "Rejected"
    CANCELLED = "Cancelled"
    BLOCKED = "Blocked"
    FAILED = "Failed"


S = State
TRANSITIONS = {
    S.PROPOSED: {S.RUNNING, S.CANCELLED, S.BLOCKED},
    S.RUNNING: {S.STAGED, S.CANCELLED, S.BLOCKED, S.FAILED},
    S.STAGED: {S.VALIDATED, S.REJECTED, S.CANCELLED, S.BLOCKED, S.FAILED},
    S.VALIDATED: {S.COMMITTED, S.CANCELLED, S.BLOCKED, S.FAILED},
}
TERMINAL = frozenset(set(State) - set(TRANSITIONS))
HOLDS_CANDIDATE = frozenset({S.STAGED, S.VALIDATED, S.COMMITTED})


def check_candidate(manifest, base, candidate):
    """Structural validation. Returns a reason string, or None if it passes.
    Semantic checks of each transform (#96) and operation preconditions are
    not done here.
    """
    op = OPERATIONS[manifest.operation]
    if candidate.manifest_digest != manifest.digest():
        return "candidate not bound to this manifest"
    if base.snapshot_id != manifest.snapshot_id or base.watermark != manifest.source_watermark:
        return "base snapshot or watermark mismatch"
    for item in candidate.items:
        if any(s not in base.raw_ids for s in item.sources):
            return "untraceable item " + item.item_id
        if item.guarantee.value > op.guarantee.value:
            return "item claims more than its operation guarantees"
        if item.tier is not op.output_tier:
            return "item written to wrong tier"
    if any(r in base.raw_ids for r in candidate.retires):
        return "candidate retires a raw record"
    return None


@dataclass(frozen=True)
class Job:
    """Immutable: each transition returns a new Job and appends to history.

    `base` is fixed by `start` and used by `validate`, so a job cannot be
    validated against a different base. `spent` is the usage charged so far,
    `verdict` the AMC-local validation result and `log` the failure log.
    """
    manifest: JobManifest
    state: State = State.PROPOSED
    candidate: Candidate = None
    reason: str = ""
    history: tuple = (State.PROPOSED,)
    base: BaseSnapshot = None
    spent: Usage = ZERO
    verdict: Verdict = None
    log: tuple = ()

    def __post_init__(self):
        """Reject hand-built jobs that are not consistent with a legal run. This
        is a consistency check, not a capability: Python callers can still
        forge objects, so trust decisions stay in the #71 kernel.
        """
        m = self.manifest
        if type(m) is not JobManifest:
            raise ValueError("invalid manifest")
        h = self.history
        if (type(h) is not tuple or not h or h[0] is not S.PROPOSED or h[-1] is not self.state or
                any(b not in TRANSITIONS.get(a, ()) for a, b in zip(h, h[1:]))):
            raise ValueError("history is not a legal path")
        holds = self.state in HOLDS_CANDIDATE
        if holds != (type(self.candidate) is Candidate) or (not holds and self.candidate is not None):
            raise ValueError("candidate present only in Staged/Validated/Committed")
        started = S.RUNNING in h
        if started != (type(self.base) is BaseSnapshot) or (not started and self.base is not None):
            raise ValueError("base is pinned exactly when the job has started")
        if started and (self.base.snapshot_id != m.snapshot_id or
                        self.base.watermark != m.source_watermark):
            raise ValueError("pinned base does not match the manifest")
        if type(self.spent) is not Usage or (self.verdict is not None and type(self.verdict) is not Verdict):
            raise ValueError("invalid spent or verdict")
        if type(self.log) is not tuple or not all(
                type(e) is tuple and len(e) == 2 and type(e[0]) is State and type(e[1]) is str
                for e in self.log):
            raise ValueError("invalid log")
        if self.state in (S.VALIDATED, S.COMMITTED):
            if self.verdict is not Verdict.PASS or not m.budget.admits(self.spent):
                raise ValueError("validated job needs a passing verdict within budget")
            if check_candidate(m, self.base, self.candidate):
                raise ValueError("candidate does not pass check_candidate")
        if self.state is S.REJECTED and self.verdict is not Verdict.REJECT:
            raise ValueError("rejected job needs a reject verdict")

    def _to(self, state, candidate=None, reason="", **kw):
        if state not in TRANSITIONS.get(self.state, ()):
            raise ValueError("illegal transition %s -> %s" % (self.state.value, state.value))
        log = self.log + (((state, reason),) if reason else ())
        return replace(self, state=state, candidate=candidate, reason=reason,
                       history=self.history + (state,), log=log, **kw)

    def _require(self, state):
        if self.state is not state:
            raise ValueError("illegal transition from " + self.state.value)

    def start(self, base):
        """Pin the base. A mismatch blocks the job (verdict UNKNOWN); it is the
        only place a base is compared, so the outcome is always Blocked."""
        self._require(S.PROPOSED)
        if type(base) is not BaseSnapshot:
            raise ValueError("invalid base")
        m = self.manifest
        if base.snapshot_id != m.snapshot_id or base.watermark != m.source_watermark:
            return self._to(S.BLOCKED, reason="base snapshot or watermark mismatch",
                            verdict=Verdict.UNKNOWN)
        return self._to(S.RUNNING, base=base)

    def stage(self, candidate, usage):
        """Over budget -> Blocked with no candidate kept: no partial publish."""
        self._require(S.RUNNING)
        if type(candidate) is not Candidate or type(usage) is not Usage:
            raise ValueError("invalid candidate or usage")
        spent = self.spent + usage
        budget = self.manifest.budget
        if not budget.admits(self.spent, usage) or len(candidate.items) > budget.max_items:
            return self._to(S.BLOCKED, reason="budget exhausted before staging",
                            spent=spent, verdict=Verdict.UNKNOWN)
        return self._to(S.STAGED, candidate, spent=spent)

    def validate(self, cost):
        """Charge the validation cost, then check against the pinned base."""
        self._require(S.STAGED)
        if type(cost) is not Usage:
            raise ValueError("invalid validation cost")
        spent = self.spent + cost
        if not self.manifest.budget.admits(self.spent, cost):
            return self._to(S.BLOCKED, reason="budget exhausted during validation",
                            spent=spent, verdict=Verdict.UNKNOWN)
        reason = check_candidate(self.manifest, self.base, self.candidate)
        if reason:
            return self._to(S.REJECTED, reason=reason, spent=spent, verdict=Verdict.REJECT)
        return self._to(S.VALIDATED, self.candidate, spent=spent, verdict=Verdict.PASS)

    def commit(self, current_snapshot_id, published_digest):
        """Validated is not Committed. The caller passes what the #99 publisher
        observed: the current base and the candidate digest it published. A
        moved base blocks the job (re-base needs a new manifest); a receipt for
        other content fails it.
        """
        self._require(S.VALIDATED)
        if current_snapshot_id != self.manifest.snapshot_id:
            return self._to(S.BLOCKED, reason="base moved; re-base and re-validate")
        if published_digest != self.candidate.digest():
            return self._to(S.FAILED, reason="publish receipt does not match candidate digest")
        reason = check_candidate(self.manifest, self.base, self.candidate)
        if reason:
            return self._to(S.FAILED, reason="re-check at commit failed: " + reason)
        return self._to(S.COMMITTED, self.candidate)

    def cancel(self, reason="cancelled"):
        return self._to(S.CANCELLED, reason=reason)

    def fail(self, reason):
        if type(reason) is not str or not reason:
            raise ValueError("failure needs a reason")
        return self._to(S.FAILED, reason=reason)

    def visible_items(self):
        """Only a committed job exposes items; everything else exposes none."""
        return self.candidate.items if self.state is S.COMMITTED else ()

    def result(self):
        """Job output record (see `$defs/result` in docs/amc-job.schema.json)."""
        c = self.candidate
        return {
            "schema_version": SCHEMA_VERSION,
            "job_id": self.manifest.job_id,
            "manifest_digest": self.manifest.digest(),
            "state": self.state.value,
            "verdict": self.verdict.value if self.verdict else None,
            "candidate_digest": c.digest() if c else None,
            "mapping": [i.as_dict() for i in c.items] if c else [],
            "diff": {"added": [i.item_id for i in c.items] if c else [],
                     "retired": list(c.retires) if c else []},
            "cost": self.spent.as_dict(),
            "failure_log": [{"state": s.value, "reason": r} for s, r in self.log],
        }
