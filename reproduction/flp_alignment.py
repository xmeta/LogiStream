"""Local #73 source alignment only. No PEG, Lean, foreign code or certificate."""
from dataclasses import dataclass, field
from hashlib import sha256
import json

from reproduction.lean_preflight import generate

# Local pins for the observed grammar and --explain renderer, not TSV fields.
PINS = (
    "xmeta/lojban-proof", "d0eaa120df517b707b73a8533d44215665542ed8",
    "experiments/flp0/src/profile.rs",
    "cf4ffae42bf30327fa58a2c114734c4d5596f390af281f65da1d3974c719a671",
    "experiments/flp0/src/bridge.rs",
    "2ce7105dce5b6d6509747c89827f35bd276e7dfe2676e7dea7bf0cb917bd103b",
)
WORDS = ("broda", "brode", "brodi")


@dataclass(frozen=True)
class Alignment:
    """Trusted caller's manual selection, never populated by the observation."""
    pins: tuple
    source_sha256: str
    envelope_sha256: str
    slots: tuple  # (P-index, exact ground atom), one row per distinct atom


@dataclass(frozen=True)
class Observation:
    pins: tuple
    source: bytes
    explanation: bytes


@dataclass(frozen=True)
class AlignmentResult:
    reason: str
    occurrences: tuple = ()
    evidence_sha256: str = ""
    confidence: str = field(default="UNKNOWN", init=False)


def _digest(data):
    return sha256(data).hexdigest()


def _render(atoms, slots):
    # Build the one permitted right spine from trusted ordered IR. All
    # generated characters are ASCII so offsets are UTF-8 byte positions.
    spans = []
    leaves = []
    source = ""

    def emit(i):
        nonlocal source
        start = len(source)
        if i + 1 < len(atoms):
            source += "lo du'u "
        a = atoms[i]
        slot = slots[a]
        left = len(spans)
        begin = len(source)
        source += WORDS[slot]
        lean = f"P{slot}"
        spans.append((begin, len(source), f"Atom({slot})", lean))
        leaves.append((left, begin, len(source), slot, a))
        if i + 1 == len(atoms):
            return left, lean
        source += " kei cu nibli lo du'u "
        right, child = emit(i + 1)
        source += " kei"
        lean = f"({lean} -> {child})"
        spans.append((start, len(source), f"Arrow({left}, {right})", lean))
        return len(spans) - 1, lean

    emit(0)
    lines = ["id\tbytes\tsource\tir\tlean\n"]
    for i, (start, stop, node, ty) in enumerate(spans):
        lines.append(f"{i}\t{start}..{stop}\t{source[start:stop]}\t{node}\t{ty}\n")
    return source.encode(), "".join(lines).encode(), tuple(leaves)


def align(profile, target, approved, observation):
    """Equality against a local reconstruction, not proof of origin or meaning."""
    if type(approved) is not Alignment:
        return AlignmentResult("NoMapping")
    if type(observation) is not Observation:
        return AlignmentResult("Unsupported")
    for pins in (approved.pins, observation.pins):
        if (type(pins) is not tuple or len(pins) != len(PINS)
                or not all(type(x) is str for x in pins) or pins != PINS):
            return AlignmentResult("WrongRevision")
    source, explanation = observation.source, observation.explanation
    if type(source) is not bytes or type(explanation) is not bytes:
        return AlignmentResult("Unsupported")
    if len(source) > 4096 or len(explanation) > 65536:
        return AlignmentResult("Exhausted")
    try:
        # Reuses the stage-1 generator's strict ground-IR shape and size checks.
        envelope = generate(profile, target).envelope
        if (type(approved.envelope_sha256) is not str or type(approved.source_sha256) is not str
                or approved.envelope_sha256 != _digest(envelope)
                or approved.source_sha256 != _digest(source)):
            return AlignmentResult("WrongBinding")
        atoms = (*target.assumptions, target.query)
        if type(approved.slots) is not tuple or not 1 <= len(approved.slots) <= 3:
            return AlignmentResult("NoMapping")
        slots = {}
        for row in approved.slots:
            if type(row) is not tuple or len(row) != 2:
                return AlignmentResult("NoMapping")
            n, a = row
            if (type(n) is not int or not 0 <= n <= 2 or type(a) is not tuple
                    or len(a) != 3 or not all(type(x) is str for x in a) or a not in atoms):
                return AlignmentResult("NoMapping")
            if a in slots or n in slots.values():
                return AlignmentResult("Ambiguous")
            slots[a] = n
        if set(slots) != set(atoms):
            return AlignmentResult("NoMapping")
        expected, tsv, leaves = _render(atoms, slots)
        if source != expected or explanation != tsv:
            return AlignmentResult("Mismatch")
        evidence = ("local-flp-alignment-v1", PINS, _digest(source), _digest(tsv),
                    _digest(envelope), sorted(approved.slots), leaves)
        return AlignmentResult("AlignedOnly", leaves,
                               _digest(json.dumps(evidence, separators=(",", ":")).encode()))
    except (TypeError, ValueError, AttributeError, RecursionError):
        return AlignmentResult("Unsupported")
