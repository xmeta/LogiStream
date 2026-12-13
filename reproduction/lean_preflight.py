"""#73 stage 1 subset. Inert bytes only; no Lean invocation or admission API."""
from dataclasses import dataclass, field
from hashlib import sha256
import json
import re

from logistream.core.semantic_core import Snapshot, valid

STANDARD = frozenset({"propext", "Quot.sound", "Classical.choice"})
DENY = frozenset({"sorryAx", "Lean.ofReduceBool", "Lean.trustCompiler"})
PREDICATES = ("ancestor", "likes", "parent", "prami")
MAX_BYTES = 65536


@dataclass(frozen=True)
class Limits:
    wall_ms: int = 10000
    memory_bytes: int = 268435456
    heartbeats: int = 100000
    io_bytes: int = MAX_BYTES


@dataclass(frozen=True)
class Profile:
    # Trusted local pins. The issuer namespace must not be reused across issuers.
    issuer: str
    theory: int
    policy: int
    axioms: tuple
    rules: tuple
    lean_version: str
    toolchain: bytes
    init_revision: str
    init_content: bytes
    standard: tuple = ()
    limits: Limits = Limits()


@dataclass(frozen=True)
class Target:
    snapshot: Snapshot
    query: tuple
    assumptions: tuple
    # Only a generated named axiom/rule reference or identity term, never source.
    witness: str


@dataclass(frozen=True)
class Bundle:
    envelope: bytes
    prelude: bytes
    artifact: bytes
    check: bytes


@dataclass(frozen=True)
class AuditVerdict:
    reason: str
    empirical: tuple = ()
    evidence: tuple = ()

    confidence: str = field(default="UNKNOWN", init=False)


def _digest(data):
    return sha256(data).hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _require(test):
    if not test:
        raise ValueError("unsupported preflight input")


def _atom(a):
    _require(type(a) is tuple and len(a) == 3 and
             all(type(x) is str and len(x) <= 32 for x in a) and valid(a))
    return a


def _inputs(p, t):
    _require(type(p) is Profile and type(t) is Target and type(t.snapshot) is Snapshot)
    _require(0 <= t.snapshot.version < 2**64 and len(t.snapshot.facts) <= 64
             and len(t.snapshot.rules) <= 576)
    for atom in t.snapshot.facts:
        _atom(atom)
    _require(type(p.issuer) is str and re.fullmatch("[0-9a-f]{32}", p.issuer))
    _require(type(p.init_revision) is str and re.fullmatch("[0-9a-f]{40}", p.init_revision))
    _require(type(p.lean_version) is str and re.fullmatch(r"4\.[0-9]{1,3}\.[0-9]{1,3}", p.lean_version))
    _require(all(type(n) is int and 0 < n < 2**64 for n in (p.theory, p.policy)))
    _require(type(p.limits) is Limits)
    _require(all(type(v) is int and 0 < v <= ceiling for v, ceiling in
                 zip(vars(p.limits).values(), vars(Limits()).values(), strict=True)))
    _require(all(type(b) is bytes and 0 < len(b) <= MAX_BYTES for b in (p.toolchain, p.init_content)))
    for rows, cap in ((p.axioms, 32), (p.rules, 32), (p.standard, 3), (t.assumptions, 16)):
        _require(type(rows) is tuple and len(rows) <= cap)
    _require(all(type(s) is str and len(s) <= 32 and s in STANDARD for s in p.standard))
    _require(len(set(p.standard)) == len(p.standard))
    for atom in (*p.axioms, *t.assumptions, t.query):
        _atom(atom)
    for rule in (*p.rules, *t.snapshot.rules):
        _require(type(rule) is tuple and len(rule) == 2)
        head, body = rule
        _require(type(body) is tuple and 1 <= len(body) <= 8)
        for atom in (head, *body):
            _atom(atom)
    _require(len(set(p.axioms)) == len(p.axioms) and len(set(p.rules)) == len(p.rules))


def generate(p, t):
    """Regenerate every file from the caller's pinned theory and target."""
    _inputs(p, t)
    ns = f"LogiStream.T{p.theory}"
    axioms = sorted(p.axioms)
    rules = sorted(p.rules)
    atoms = [*axioms, *t.assumptions, t.query]
    for head, body in rules:
        atoms.extend((head, *body))
    constants = sorted({x for a in atoms for x in a[1:]})

    def render(a):
        return f"({ns}.{a[0]} {ns}.C.c_{a[1]} {ns}.C.c_{a[2]})"

    lines = ["import Init", f"namespace {ns}", "inductive C where"]
    lines.extend(f"  | c_{x}" for x in constants)
    lines.extend(f"opaque {k} : C → C → Prop" for k in PREDICATES)
    names = []
    for i, a in enumerate(axioms):
        names.append(f"{ns}.ax_{i}")
        lines.append(f"axiom ax_{i} : {render(a)}")
    for i, (head, body) in enumerate(rules):
        names.append(f"{ns}.rule_{i}")
        ty = " → ".join(map(render, (*body, head)))
        lines.append(f"axiom rule_{i} : {ty}")
    lines.append(f"end {ns}")
    prelude = ("\n".join(lines) + "\n").encode()
    statement = " → ".join(map(render, (*t.assumptions, t.query)))
    theorem = "Candidate.result"
    check_name = "Audit.check"
    _require(type(t.witness) is str and len(t.witness) <= 128 and t.witness in (*names, "identity"))
    term = "fun h => h" if t.witness == "identity" else t.witness
    artifact = f"import {ns}\ntheorem {theorem} : {statement} := {term}\n".encode()
    check = (f"import Candidate\ntheorem {check_name} : {statement} := {theorem}\n"
             f"#print axioms {check_name}\n").encode()
    envelope = _json(dict(
        schema="lean-preflight-v1", issuer=p.issuer, theory=p.theory, policy=p.policy,
        snapshot=t.snapshot.identity, lean=p.lean_version, toolchain=_digest(p.toolchain),
        dependencies=[["Init", p.init_revision, _digest(p.init_content)]],
        prelude=_digest(prelude), artifact=_digest(artifact), check=_digest(check),
        standard=sorted(p.standard), query=t.query, assumptions=t.assumptions,
        statement=statement, statement_sha256=_digest(statement.encode()),
        theorem=theorem, wrapper=check_name, limits=vars(p.limits),
        generator="ground-v1", auditor="record-v1", replay="disabled"))
    return Bundle(envelope, prelude, artifact, check)


def _object(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _decode(data):
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=_object)
    _require(type(obj) is dict and _json(obj) == data)
    return obj


def audit(profile, target, bundle, report):
    """Check an untrusted canonical JSON record. No branch returns a certificate."""
    try:
        _require(type(bundle) is Bundle and type(report) is bytes)
        parts = (*vars(bundle).values(), report)
        _require(all(type(b) is bytes for b in parts))
        if sum(map(len, parts)) > MAX_BYTES:
            return AuditVerdict("Exhausted")
        _inputs(profile, target)
        hashes = tuple(map(_digest, parts))
        try:
            env = _decode(bundle.envelope)
        except (ValueError, RecursionError):
            return AuditVerdict("Mismatch", evidence=hashes)
        if (env.get("issuer"), env.get("theory")) != (profile.issuer, profile.theory):
            return AuditVerdict("WrongTheory", evidence=hashes)
        if env.get("snapshot") != target.snapshot.identity:
            return AuditVerdict("WrongSnapshot", evidence=hashes)
        if bundle != generate(profile, target):
            return AuditVerdict("Mismatch", evidence=hashes)
        if sum(map(len, parts)) > profile.limits.io_bytes:
            return AuditVerdict("Exhausted", evidence=hashes)
        empirical = tuple(a for a in target.assumptions if a not in profile.axioms)
        try:
            row = _decode(report)
            _require(set(row) == {"envelope", "status", "axioms"})
            _require(row["envelope"] == hashes[0] and type(row["status"]) is str)
            deps = row["axioms"]
            _require(type(deps) is list and len(deps) <= 67 and
                     all(type(n) is str and len(n) <= 128 for n in deps))
            _require(deps == sorted(set(deps)))
            if row["status"] in ("timeout", "memory", "heartbeats", "io"):
                return AuditVerdict("Exhausted", empirical, hashes)
            _require(row["status"] == "clean")
            # The two templates can reference at most one prelude axiom.
            # A claimed clean list must at least match this syntactic constraint.
            required = [] if target.witness == "identity" else [target.witness]
            _require(not DENY.intersection(deps) and deps == required)
            if target.witness == "identity":
                _require(target.assumptions == (target.query,))
            elif ".ax_" in target.witness:
                i = int(target.witness.split("_")[-1])
                _require(not target.assumptions and sorted(profile.axioms)[i] == target.query)
            else:
                i = int(target.witness.split("_")[-1])
                _require(sorted(profile.rules)[i] == (target.query, target.assumptions))
        except (ValueError, RecursionError):
            return AuditVerdict("Invalid", empirical, hashes)
        return AuditVerdict("ConsistentRecordOnly", empirical, hashes)
    except (ValueError, TypeError, RecursionError, AttributeError):
        return AuditVerdict("Invalid")
