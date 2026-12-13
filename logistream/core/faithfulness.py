"""Semantic faithfulness, proof validity and premise truth as separate fields (#77).

Reference contract over the finite positive ground Horn core only. A reading is
one candidate IR of the input: the atoms it asserts and the exact proposition
it asks. The semantic layer says which readings the input allows; the formal
layer says, per reading, whether that exact proposition is derivable; the
empirical layer says whether the asserted premises are true in the world.
No field is computed from another: a high translation score never upgrades a
proof, a valid proof never makes a premise true, and a missing derivation is
never reported as false. See docs/semantic-faithfulness-contract.md.
"""
from dataclasses import dataclass, field
from hashlib import sha256
import math
import re

from logistream.core.frontends import propose
from logistream.core.semantic_core import Snapshot, TOKEN, derive, valid, verify

# Semantic layer: how many readings the input allows.
UNIQUE, AMBIGUOUS, UNSUPPORTED, NO_READING = "UNIQUE", "AMBIGUOUS", "UNSUPPORTED", "NO_READING"
SEMANTIC = frozenset({UNIQUE, AMBIGUOUS, UNSUPPORTED, NO_READING})
# Formal layer, per reading. NONDERIVED is a complete negative search, not "false".
VERIFIED, NONDERIVED, INVALID = "VERIFIED", "NONDERIVED", "INVALID"
PROOF = frozenset({VERIFIED, NONDERIVED, INVALID})
# Empirical layer, per asserted premise. Never written by a proof.
UNASSESSED, SUPPORTED, REFUTED = "UNASSESSED", "SUPPORTED", "REFUTED"
TRUTH = frozenset({UNASSESSED, SUPPORTED, REFUTED})
# Final verdicts. Only ACCEPT carries a proposition as formally established.
ACCEPT, REJECT = "ACCEPT", "REJECT"
VERDICT = frozenset({ACCEPT, NONDERIVED, AMBIGUOUS, UNSUPPORTED, NO_READING, REJECT})

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_FRONTEND = re.compile(r"[a-z][a-z0-9_.-]*@[0-9A-Za-z][0-9A-Za-z_.-]*\Z")


def _atoms(value, what):
    if type(value) is not frozenset or not all(valid(a) for a in value):
        raise ValueError(what)
    return value


@dataclass(frozen=True)
class Reading:
    """One allowed interpretation: asserted premises and the exact question."""
    label: str
    premises: frozenset
    query: tuple

    def __post_init__(self):
        if type(self.label) is not str or not TOKEN.fullmatch(self.label):
            raise ValueError("reading label")
        _atoms(self.premises, "reading premises")
        if not valid(self.query):
            raise ValueError("reading query")


@dataclass(frozen=True)
class Provenance:
    """Which source text and which versioned frontend produced the readings."""
    source_sha256: str
    language: str
    frontend: str
    query_origin: str = "frontend"  # "frontend" or "caller": who chose the asked proposition

    def __post_init__(self):
        if type(self.source_sha256) is not str or not _SHA.fullmatch(self.source_sha256):
            raise ValueError("source digest")
        if type(self.language) is not str or not TOKEN.fullmatch(self.language):
            raise ValueError("language")
        if type(self.frontend) is not str or not _FRONTEND.fullmatch(self.frontend):
            raise ValueError("frontend must be name@version")
        if self.query_origin not in ("frontend", "caller"):
            raise ValueError("query origin")


@dataclass(frozen=True)
class SemanticRecord:
    """Allowed readings. `score` is an uncalibrated translation score; decide() never reads it."""
    provenance: Provenance
    status: str
    readings: tuple
    score: float | None = None

    def __post_init__(self):
        if type(self.provenance) is not Provenance or self.status not in SEMANTIC:
            raise ValueError("semantic record")
        if type(self.readings) is not tuple or not all(type(r) is Reading for r in self.readings):
            raise ValueError("readings")
        labels = [r.label for r in self.readings]
        if len(set(labels)) != len(labels):
            raise ValueError("duplicate reading label")
        if len({(r.premises, r.query) for r in self.readings}) != len(labels):
            raise ValueError("duplicate reading content")
        expected = {UNIQUE: len(labels) == 1, AMBIGUOUS: len(labels) >= 2,
                    UNSUPPORTED: not labels, NO_READING: not labels}[self.status]
        if not expected:
            raise ValueError("status does not match reading count")
        if self.score is not None and (type(self.score) is not float or not math.isfinite(self.score)):
            raise ValueError("score")


@dataclass(frozen=True)
class FormalRecord:
    """Proof state of one reading's exact proposition on one snapshot."""
    reading: str
    proposition: tuple
    base_identity: str  # trusted snapshot before the reading's premises were added
    identity: str       # reading snapshot (trusted facts plus premises)
    status: str
    proof: tuple
    assumptions: frozenset  # reading premises the proof uses
    background: frozenset   # trusted snapshot facts the proof uses
    derivable: frozenset    # every atom derivable under the reading

    def __post_init__(self):
        if type(self.reading) is not str or not valid(self.proposition) or self.status not in PROOF:
            raise ValueError("formal record")
        if not all(type(x) is str and _SHA.fullmatch(x) for x in (self.base_identity, self.identity)):
            raise ValueError("formal record")
        if type(self.proof) is not tuple:
            raise ValueError("formal record")
        for name in ("assumptions", "background", "derivable"):
            _atoms(getattr(self, name), name)
        if (self.status == VERIFIED) != bool(self.proof):
            raise ValueError("only VERIFIED carries a proof")


@dataclass(frozen=True)
class Verdict:
    status: str
    reason: str
    provenance: Provenance | None
    readings: tuple                # (label, proof status, proposition) per allowed reading
    proposition: tuple | None = None   # ACCEPT/NONDERIVED only: the exact proposition
    identity: str | None = None
    base_identity: str | None = None
    assumptions: frozenset = frozenset()
    background: frozenset = frozenset()
    common: frozenset = frozenset()    # derivable under every allowed reading (AMBIGUOUS)
    premise_truth: tuple = ()          # sorted (premise, truth) for the accepted assumptions
    reading_ir: tuple = field(default=(), repr=False)  # (premises, query) per allowed reading

    def __post_init__(self):
        if (self.status not in VERDICT or type(self.readings) is not tuple
                or type(self.reading_ir) is not tuple):
            raise ValueError("verdict")
        if not all(type(x) is tuple and len(x) == 2 for x in self.reading_ir):
            raise ValueError("reading_ir")
        if self.status in (ACCEPT, NONDERIVED):
            if (len(self.reading_ir) != 1 or self.reading_ir[0][1] != self.proposition
                    or self.identity is None or self.base_identity is None):
                raise ValueError("verdict must name one reading and its proposition")
        elif self.proposition is not None or self.assumptions or self.premise_truth:
            raise ValueError("only ACCEPT/NONDERIVED carry a proposition")
        if self.status == AMBIGUOUS and len(self.reading_ir) < 2:
            raise ValueError("ambiguous verdict needs readings")
        if self.status != ACCEPT and (self.premise_truth or self.background or self.assumptions):
            raise ValueError("only ACCEPT carries used facts")
        if self.status == ACCEPT and frozenset(a for a, _ in self.premise_truth) != self.assumptions:
            raise ValueError("premise_truth must cover exactly the assumptions")

    @property
    def grounded(self):
        """True only if ACCEPT and every assumption the proof used is SUPPORTED."""
        return self.status == ACCEPT and all(t == SUPPORTED for _, t in self.premise_truth)


def reading_snapshot(base, reading):
    """The reading's premises are added to the trusted snapshot; version and rules are kept."""
    return Snapshot(base.version, base.facts | reading.premises, base.rules)


def _slice(nodes, seen, query):
    keep, stack = set(), [seen[query]]
    while stack:
        i = stack.pop()
        if i not in keep:
            keep.add(i)
            stack.extend(nodes[i][2])
    order = sorted(keep)
    index = {old: new for new, old in enumerate(order)}
    return tuple((nodes[i][0], nodes[i][1], tuple(index[j] for j in nodes[i][2])) for i in order)


def _used(proof, reading):
    """Facts reachable from the root only; unused leaves of a supplied proof are ignored."""
    keep, stack = set(), [len(proof) - 1]
    while stack:
        i = stack.pop()
        if i not in keep:
            keep.add(i)
            stack.extend(proof[i][2])
    facts = frozenset(proof[i][0] for i in keep if proof[i][1] == -1)
    return facts & reading.premises, facts - reading.premises


def formalize(base, reading, proof=None):
    """Check (or, without a proof, derive) the reading's exact proposition.

    A supplied proof is untrusted: it must verify against reading.query on the
    reading snapshot, otherwise the record is INVALID. derive() is complete on
    the finite ground core, so a missing derivation is a sound NONDERIVED.
    """
    if type(base) is not Snapshot or type(reading) is not Reading:
        raise ValueError("formalize")
    snap = reading_snapshot(base, reading)
    nodes, seen = derive(snap)
    derivable = frozenset(seen)
    if proof is None:
        if reading.query not in seen:
            return FormalRecord(reading.label, reading.query, base.identity, snap.identity,
                                NONDERIVED, (),
                                frozenset(), frozenset(), derivable)
        proof = _slice(nodes, seen, reading.query)
    if not verify(snap, snap.identity, reading.query, proof):
        return FormalRecord(reading.label, reading.query, base.identity, snap.identity,
                            INVALID, (),
                            frozenset(), frozenset(), derivable)
    assumptions, background = _used(proof, reading)
    return FormalRecord(reading.label, reading.query, base.identity, snap.identity, VERIFIED, proof,
                        assumptions, background, derivable)


def _recheck(base, reading, formal):
    """Return None if the formal record is exactly what the trusted checker recomputes."""
    if formal.proposition != reading.query:
        return "target substitution"
    snap = reading_snapshot(base, reading)
    if formal.base_identity != base.identity or formal.identity != snap.identity:
        return "snapshot mismatch"
    _, seen = derive(snap)
    if formal.derivable != frozenset(seen):
        return "conclusion mismatch"
    if formal.status == VERIFIED:
        if not verify(snap, snap.identity, reading.query, formal.proof):
            return "invalid proof"
        if (formal.assumptions, formal.background) != _used(formal.proof, reading):
            return "assumption mismatch"
    elif formal.status == NONDERIVED:
        if reading.query in seen:
            return "derivable proposition reported NONDERIVED"
        if formal.assumptions or formal.background:
            return "assumption mismatch"
    else:
        return "invalid proof"
    return None


def decide(base, semantic, formals, truth=None):
    """Combine the three layers without letting any one stand in for another.

    `formals` must hold exactly one FormalRecord per allowed reading. `truth`
    maps asserted premises to UNASSESSED/SUPPORTED/REFUTED (default UNASSESSED);
    it is reported beside the verdict and never changes it.
    """
    if type(base) is not Snapshot or type(semantic) is not SemanticRecord or type(formals) is not tuple:
        raise ValueError("decide")
    truth = {} if truth is None else dict(truth)
    asserted = frozenset().union(*(r.premises for r in semantic.readings))
    if not all(a in asserted and type(t) is str and t in TRUTH for a, t in truth.items()):
        raise ValueError("truth must map asserted premises to a truth status")
    prov = semantic.provenance

    def verdict(status, reason, **kw):
        return Verdict(status, reason, prov, tuple(per), **kw)

    per = []
    if semantic.status in (UNSUPPORTED, NO_READING):
        if formals:
            return verdict(REJECT, "formal record without an allowed reading")
        return verdict(semantic.status, "abstain: no allowed reading")
    by_label = {}
    for f in formals:
        if type(f) is not FormalRecord or f.reading in by_label:
            return verdict(REJECT, "malformed or duplicate formal record")
        by_label[f.reading] = f
    if set(by_label) != {r.label for r in semantic.readings}:
        return verdict(REJECT, "formal records do not match allowed readings")
    for r in semantic.readings:
        reason = _recheck(base, r, by_label[r.label])
        if reason is not None:
            per.append((r.label, INVALID, r.query))
            return verdict(REJECT, reason)
        per.append((r.label, by_label[r.label].status, r.query))
    ir = tuple((r.premises, r.query) for r in semantic.readings)
    if semantic.status == AMBIGUOUS:
        common = frozenset.intersection(*(by_label[r.label].derivable for r in semantic.readings))
        return verdict(AMBIGUOUS, "abstain: several allowed readings", common=common, reading_ir=ir)
    (r,) = semantic.readings
    f = by_label[r.label]
    if f.status == NONDERIVED:
        return verdict(NONDERIVED, "not derivable (not false)", proposition=r.query,
                       identity=f.identity, base_identity=f.base_identity, reading_ir=ir)
    pt = tuple(sorted((a, truth.get(a, UNASSESSED)) for a in f.assumptions))
    return verdict(ACCEPT, "exact proposition verified under the unique reading",
                   proposition=r.query, identity=f.identity, base_identity=f.base_identity,
                   assumptions=f.assumptions,
                   background=f.background, premise_truth=pt, reading_ir=ir)


FRONTEND = "frontends@1"


def translate(language, raw, persons, query):
    """Adapter over the existing positive-only frontends: one frame, one question.

    The frontend compiles only the asserted fact; `query` is chosen by the
    caller and recorded as query_origin="caller". Anything the frontend cannot
    compile (negation, quantifiers, unknown names, other forms) becomes
    UNSUPPORTED with no reading. It is never turned into a negative fact or a
    NONDERIVED answer.
    """
    if type(raw) is not bytes:
        raise ValueError("raw must be bytes")
    name = language if type(language) is str and TOKEN.fullmatch(language) else "unknown"
    prov = Provenance(sha256(raw).hexdigest(), name, FRONTEND, "caller")
    if not valid(query):
        raise ValueError("query")
    try:
        atom = propose(language, raw, persons)
    except (ValueError, UnicodeDecodeError):
        return SemanticRecord(prov, UNSUPPORTED, ())
    return SemanticRecord(prov, UNIQUE, (Reading("r0", frozenset({atom}), query),))


# Evaluation against an independent annotation. Every input stays in the denominator.
OUTCOMES = ("faithful_accept", "unfaithful_accept", "faithful_nonderived", "unfaithful_nonderived",
            "faithful_ambiguous", "unfaithful_ambiguous", "faithful_abstain", "unfaithful_abstain",
            "reject")


def outcome(verdict, gold):
    """Classify one verdict against the gold set of allowed (premises, query) readings.

    `gold` comes from an annotation fixed before the run and independent of the
    frontend. An accepted proof whose reading is not in `gold` is an unfaithful
    acceptance, however valid the proof.
    """
    if type(verdict) is not Verdict or type(gold) is not frozenset:
        raise ValueError("outcome")
    if verdict.status in (UNSUPPORTED, NO_READING):
        # Abstaining is faithful only when the annotation allows no reading either.
        return "faithful_abstain" if not gold else "unfaithful_abstain"
    if verdict.status == REJECT:
        return "reject"
    if verdict.status == AMBIGUOUS:
        return "faithful_ambiguous" if frozenset(verdict.reading_ir) == gold else "unfaithful_ambiguous"
    ok = len(gold) == 1 and verdict.reading_ir[0] in gold
    kind = "accept" if verdict.status == ACCEPT else "nonderived"
    return ("faithful_" if ok else "unfaithful_") + kind


def tally(outcomes):
    """Counts and rates over all inputs; abstentions and rejections are never dropped."""
    outcomes = list(outcomes)
    if not outcomes or any(o not in OUTCOMES for o in outcomes):
        raise ValueError("tally")
    counts = {o: outcomes.count(o) for o in OUTCOMES}
    n = len(outcomes)
    return {"n": n, "counts": counts,
            "unfaithful_accept_rate": counts["unfaithful_accept"] / n,
            "faithful_accept_rate": counts["faithful_accept"] / n}
