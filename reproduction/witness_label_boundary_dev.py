"""Synthetic selected-witness label contract, not authentication or training."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from logistream.core import faithfulness as fa


def token(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value) is not None


def digest(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def atom(value):
    return type(value) is tuple and len(value) == 3 and all(token(x) for x in value)


@dataclass(frozen=True)
class Scope:
    base_identity: str
    reading_identity: str
    context: str
    version: int
    query: tuple
    polarity: str


@dataclass(frozen=True)
class Provenance:
    source: str
    sha256: str


@dataclass(frozen=True)
class LeafLabel:
    scope: Scope
    premise: tuple
    status: str
    provenance: Provenance


@dataclass(frozen=True)
class Observation:
    plan_key: str
    trial: str
    proof: tuple


def scoped(s):
    return (type(s) is Scope and digest(s.base_identity) and digest(s.reading_identity)
            and token(s.context) and type(s.version) is int and s.version >= 0
            and atom(s.query) and type(s.polarity) is str and s.polarity == "+")


def labeled(x):
    return (type(x) is LeafLabel and scoped(x.scope) and atom(x.premise)
            and type(x.status) is str and x.status in (fa.SUPPORTED, fa.REFUTED)
            and type(x.provenance) is Provenance and token(x.provenance.source)
            and digest(x.provenance.sha256))


def proof_typed(value):
    return (type(value) is tuple and bool(value)
            and all(type(step) is tuple and len(step) == 3 and atom(step[0])
                    and type(step[1]) is int and type(step[2]) is tuple
                    and all(type(i) is int for i in step[2]) for step in value))


def project(base, reading, scope, proof, oracle_labels):
    """Trust side fixes base, reading, scope, and labels independently."""
    row = dict(scope=scope, witness=None, observation="UNOBSERVED", leaves=(),
               eligible=False, alternatives="UNOBSERVED", conclusion_truth=fa.UNASSESSED,
               annotation_axis=None, fault_axis="UNASSESSED")
    if not scoped(scope):
        return row | {"observation": "MALFORMED_SCOPE"}
    snapshot = fa.reading_snapshot(base, reading)
    if (scope.base_identity, scope.reading_identity, scope.version, scope.query) != (
            base.identity, snapshot.identity, base.version, reading.query):
        return row | {"observation": "SCOPE_MISMATCH"}
    if proof is None:
        return row
    if not proof_typed(proof):
        return row | {"observation": "MALFORMED_PROOF"}
    formal = fa.formalize(base, reading, proof)
    if formal.status != fa.VERIFIED:
        return row | {"observation": "INVALID_PROOF", "fault_axis": "PROOF"}
    witness = sha256(json.dumps(formal.proof, separators=(",", ":")).encode()).hexdigest()
    row |= {"witness": witness, "observation": "OBSERVED"}
    # Never discard a malformed opposite annotation and proceed with a positive.
    if type(oracle_labels) is not tuple or not all(labeled(x) for x in oracle_labels):
        return row | {"observation": "MALFORMED_ORACLE"}
    leaves = []
    for premise in sorted(formal.assumptions | formal.background):
        claims = [x for x in oracle_labels if x.scope == scope and x.premise == premise]
        statuses = {x.status for x in claims}
        status = next(iter(statuses)) if len(statuses) == 1 else (
            "CONFLICT" if statuses else fa.UNASSESSED)
        provenance = tuple(sorted({(x.provenance.source, x.provenance.sha256) for x in claims}))
        leaves.append((premise, status, provenance))
    eligible = bool(leaves) and all(s in (fa.SUPPORTED, fa.REFUTED) for _, s, _ in leaves)
    fault = "UNASSESSED"
    if eligible:
        fault = ("REFUTED_USED_PREMISE" if any(s == fa.REFUTED for _, s, _ in leaves)
                 else "NO_OBSERVED_PREMISE_FAULT")
    return row | {"leaves": tuple(leaves), "eligible": eligible,
                  "annotation_axis": "PREMISE_TRUTH" if leaves else None, "fault_axis": fault}


def plan_key(plan, scope):
    """Identify the frozen cohort and scope; not an authenticated token."""
    if (type(plan) is not tuple or not plan or not all(token(t) for t in plan)
            or len(set(plan)) != len(plan) or not scoped(scope)):
        raise ValueError("malformed frozen plan or scope")
    manifest = ("selected-witness-plan/v1", plan, scope.base_identity,
                scope.reading_identity, scope.context, scope.version,
                scope.query, scope.polarity)
    payload = json.dumps(manifest, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return sha256(b"logistream:r05:plan\0" + payload).hexdigest()


def evaluate_plan(plan, observations, base, reading, scope, oracle_labels):
    """A trusted frozen cohort pins slots; observations cannot add slots."""
    trusted_key = plan_key(plan, scope)
    if type(observations) is not tuple:
        raise ValueError("malformed observation collection")
    by_id = {}
    for obs in observations:
        if (type(obs) is not Observation or not digest(obs.plan_key)
                or obs.plan_key != trusted_key or not token(obs.trial)
                or obs.trial not in plan or obs.trial in by_id):
            raise ValueError("wrong plan, unknown slot or replayed observation")
        if obs.proof is None:
            raise ValueError("an absent observation has no record")
        by_id[obs.trial] = obs.proof
    rows = tuple((t, project(base, reading, scope, by_id.get(t), oracle_labels)) for t in plan)
    return {"plan_key": trusted_key, "trials": len(plan),
            "eligible_selected_witnesses": sum(r["eligible"] for _, r in rows), "rows": rows}
