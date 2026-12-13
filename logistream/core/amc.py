"""AMC (#94): consolidation job contract. Reference only, stdlib, deterministic.

This module fixes what a consolidation job is bound to and which state changes
are legal. It does not compress, summarise or publish anything: atomic publish
and rollback belong to #99, semantic checks of transforms to #96, and promotion
to confirmed knowledge only to the trust path of #71-#73. No item produced here
is ever certain; see docs/amc-consolidation.md.
"""
from dataclasses import dataclass, fields
from enum import Enum
from hashlib import sha256
import json
import re

HEX64 = re.compile("[0-9a-f]{64}")
NAME = re.compile("[a-z0-9][a-z0-9._-]{0,63}")
MAX_ITEMS = 4096
MAX_SOURCES = 256


class Tier(Enum):
    RAW = "raw"
    STRUCTURED = "structured"
    WORKING = "working"
    SKILL = "skill"


class Guarantee(Enum):
    """Ordered from strongest to weakest. An item may not claim more than its operation."""
    LOSSLESS = 3      # bytes/records reconstructible exactly
    EQUIVALENCE = 2   # logically equivalent under a named theory, checked by #96
    APPROXIMATE = 1   # information may be lost; never exact, never certain


@dataclass(frozen=True)
class OperationKind:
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
    OperationKind("index", Guarantee.LOSSLESS, Tier.WORKING,
                  ("rebuildable from sources",), "none; derived and discardable"),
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
EPISTEMIC = ("UNVERIFIED", "CONDITIONAL", "UNKNOWN")  # never Axiomatic/Proven/confirmed


def _int(value, name, low=0):
    if type(value) is not int or not low <= value < 2**63:
        raise ValueError("invalid " + name)


def _name(value, what):
    if type(value) is not str or not NAME.fullmatch(value):
        raise ValueError("invalid " + what)


@dataclass(frozen=True)
class Budget:
    """Caps cover candidate, scratch space and validation, not only the operator."""
    max_steps: int
    max_bytes: int
    max_items: int

    def __post_init__(self):
        for f in fields(self):
            _int(getattr(self, f.name), f.name, 1)
        if self.max_items > MAX_ITEMS:
            raise ValueError("invalid max_items")

    def admits(self, usage):
        return (type(usage) is Usage and usage.steps <= self.max_steps and
                usage.bytes <= self.max_bytes and usage.items <= self.max_items)


@dataclass(frozen=True)
class Usage:
    steps: int
    bytes: int
    items: int

    def __post_init__(self):
        for f in fields(self):
            _int(getattr(self, f.name), f.name)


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

    def __post_init__(self):
        _name(self.job_id, "job_id")
        if type(self.snapshot_id) is not str or not HEX64.fullmatch(self.snapshot_id):
            raise ValueError("invalid snapshot_id")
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

    def canonical(self):
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        data["budget"] = {f.name: getattr(self.budget, f.name) for f in fields(Budget)}
        return json.dumps(data, sort_keys=True, separators=(",", ":"))

    def digest(self):
        return sha256(self.canonical().encode()).hexdigest()


@dataclass(frozen=True)
class BaseSnapshot:
    """What the job pinned. The caller obtains it from the history store (#35)."""
    snapshot_id: str
    watermark: int
    raw_ids: frozenset

    def __post_init__(self):
        if type(self.snapshot_id) is not str or not HEX64.fullmatch(self.snapshot_id):
            raise ValueError("invalid snapshot_id")
        _int(self.watermark, "watermark")
        if type(self.raw_ids) is not frozenset or not all(type(r) is str and r for r in self.raw_ids):
            raise ValueError("invalid raw_ids")


@dataclass(frozen=True)
class DerivedItem:
    item_id: str
    tier: Tier
    sources: tuple
    guarantee: Guarantee
    epistemic: str = "UNVERIFIED"

    def __post_init__(self):
        if type(self.item_id) is not str or not self.item_id:
            raise ValueError("invalid item_id")
        if type(self.tier) is not Tier or self.tier is Tier.RAW:
            raise ValueError("derived items cannot be raw")
        if (type(self.sources) is not tuple or not 0 < len(self.sources) <= MAX_SOURCES or
                not all(type(s) is str and s for s in self.sources) or
                len(set(self.sources)) != len(self.sources)):
            raise ValueError("every derived item cites distinct raw sources")
        if type(self.guarantee) is not Guarantee:
            raise ValueError("invalid guarantee")
        if self.epistemic not in EPISTEMIC:
            raise ValueError("consolidation cannot produce a certain state")


@dataclass(frozen=True)
class Candidate:
    manifest_digest: str
    items: tuple

    def __post_init__(self):
        if type(self.manifest_digest) is not str or not HEX64.fullmatch(self.manifest_digest):
            raise ValueError("invalid manifest_digest")
        if (type(self.items) is not tuple or len(self.items) > MAX_ITEMS or
                not all(type(i) is DerivedItem for i in self.items)):
            raise ValueError("invalid items")
        if len({i.item_id for i in self.items}) != len(self.items):
            raise ValueError("duplicate item_id")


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
    S.STAGED: {S.VALIDATED, S.REJECTED, S.CANCELLED, S.FAILED},
    S.VALIDATED: {S.COMMITTED, S.CANCELLED, S.BLOCKED},
}
TERMINAL = frozenset(set(State) - set(TRANSITIONS))


def check_candidate(manifest, base, candidate):
    """Structural validation. Returns a reason string, or None if it passes.
    Semantic checks of each transform (#96) are not done here.
    """
    op = OPERATIONS[manifest.operation]
    if candidate.manifest_digest != manifest.digest():
        return "candidate not bound to this manifest"
    if base.snapshot_id != manifest.snapshot_id or base.watermark != manifest.source_watermark:
        return "base snapshot or watermark mismatch"
    for item in candidate.items:
        missing = [s for s in item.sources if s not in base.raw_ids]
        if missing:
            return "untraceable item " + item.item_id
        if item.guarantee.value > op.guarantee.value:
            return "item claims more than its operation guarantees"
        if item.tier is not op.output_tier:
            return "item written to wrong tier"
    return None


@dataclass(frozen=True)
class Job:
    """Immutable: each transition returns a new Job and appends to history."""
    manifest: JobManifest
    state: State = State.PROPOSED
    candidate: Candidate = None
    reason: str = ""
    history: tuple = (State.PROPOSED,)

    def __post_init__(self):
        """Reject hand-built jobs whose history is not a legal path. This is a
        consistency check, not a capability: Python callers can still forge
        objects, so trust decisions stay in the #71 kernel.
        """
        if type(self.manifest) is not JobManifest:
            raise ValueError("invalid manifest")
        h = self.history
        if (type(h) is not tuple or not h or h[0] is not S.PROPOSED or h[-1] is not self.state or
                any(b not in TRANSITIONS.get(a, ()) for a, b in zip(h, h[1:]))):
            raise ValueError("history is not a legal path")
        holds = self.state in (S.STAGED, S.VALIDATED, S.COMMITTED)
        if holds != (type(self.candidate) is Candidate) or (not holds and self.candidate is not None):
            raise ValueError("candidate present only in Staged/Validated/Committed")

    def _to(self, state, candidate=None, reason=""):
        if state not in TRANSITIONS.get(self.state, ()):
            raise ValueError("illegal transition %s -> %s" % (self.state.value, state.value))
        return Job(self.manifest, state, candidate, reason, self.history + (state,))

    def _require(self, state):
        if self.state is not state:
            raise ValueError("illegal transition from " + self.state.value)

    def start(self, base):
        self._require(S.PROPOSED)
        if type(base) is not BaseSnapshot:
            raise ValueError("invalid base")
        m = self.manifest
        if base.snapshot_id != m.snapshot_id or base.watermark != m.source_watermark:
            return self._to(S.BLOCKED, reason="base snapshot or watermark mismatch")
        return self._to(S.RUNNING)

    def stage(self, candidate, usage):
        """Over budget -> Blocked with no candidate kept: no partial publish."""
        self._require(S.RUNNING)
        if type(candidate) is not Candidate or type(usage) is not Usage:
            raise ValueError("invalid candidate or usage")
        if not self.manifest.budget.admits(usage) or len(candidate.items) > self.manifest.budget.max_items:
            return self._to(S.BLOCKED, reason="budget exhausted; result UNKNOWN")
        return self._to(S.STAGED, candidate)

    def validate(self, base):
        self._require(S.STAGED)
        if type(base) is not BaseSnapshot:
            raise ValueError("invalid base")
        reason = check_candidate(self.manifest, base, self.candidate)
        if reason:
            return self._to(S.REJECTED, reason=reason)
        return self._to(S.VALIDATED, self.candidate)

    def commit(self, current_snapshot_id, published_digest):
        """Validated is not Committed. The caller passes what the #99 publisher
        observed; a moved base blocks the job (re-base needs a new manifest).
        """
        self._require(S.VALIDATED)
        if current_snapshot_id != self.manifest.snapshot_id:
            return self._to(S.BLOCKED, reason="base moved; re-base and re-validate")
        if published_digest != self.manifest.digest():
            raise ValueError("publish receipt does not match manifest")
        return self._to(S.COMMITTED, self.candidate)

    def cancel(self, reason="cancelled"):
        return self._to(S.CANCELLED, reason=reason)

    def fail(self, reason):
        return self._to(S.FAILED, reason=reason)

    def visible_items(self):
        """Only a committed job exposes items; everything else exposes none."""
        return self.candidate.items if self.state is S.COMMITTED else ()
