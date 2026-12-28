"""Development-only, hand-grounded CELLxGENE sex-field comparison.

This reference is confined to tissue and a finite, source-pinned profile. It
does not parse AnnData, run the official validator, evaluate other fields,
authenticate sources/callers or establish real-world facts. ALLOW/DENY are
only the local field-value decision (including observed required-field
absence); categorical dtype, column structure and dataset validity are not
checked. The caller must supply trustworthy observations and the declared
profile completeness.
Budget = combined logical Horn-kernel ticks for the two goals; Python
conversion, binding/lookup, memory, I/O, and wall time are not measured.
"""
from dataclasses import dataclass
from enum import Enum
import json

from reproduction.horn_budget_solver import Query
from reproduction.horn_indexed_original_dev import run_horn_original_arm
from reproduction.horn_original_check import check_original


PROFILE = "cellxgene-sex-tissue-hand-grounded/1"
# Source identity is the pinned repository, commit, blob, path and line ranges.
SCHEMA_COMMIT = "c843f93e8c93b36ae22374cbf950524ad0031c99"
# Ontology evidence is the PATO OBO file at the pinned release's commit,
# not an execution or byte-equivalence test of the schema's OWL dependency.
SOURCES = (
    ("5.2.0",
     ("chanzuckerberg/single-cell-curation", SCHEMA_COMMIT,
      "8944cf14eeadf8cf85d70674870644a8e347b91f", "schema/5.2.0/schema.md",
      ((207, 223), (831, 847), (982, 997))),
     ("pato-ontology/pato", "aaa3e95b84def3d852234dd770af35752423d745",
      "d4517c745a48a754b2a27cf87f41958a7d79503c", "pato.obo",
      ((2282, 2297),))),
    ("7.1.0",
     ("chanzuckerberg/single-cell-curation", SCHEMA_COMMIT,
      "9e8394c505b1fc884e0687e3325130434b1b6b88", "schema/7.1.0/schema.md",
      ((219, 240), (1003, 1024), (1225, 1246))),
     ("pato-ontology/pato", "3c8f76d30e446a621932c84260d0a3887e73dc54",
      "2f19ce44686d6a3cb957acdea9c8dbf25c63274e", "pato.obo",
      ((2287, 2302),))),
)
ATOMS = (
    (1, "schema_5_2_0"), (2, "schema_7_1_0"), (3, "tissue"),
    (4, "taxon_6239"), (5, "taxon_9606"),
    (6, "pato_0000383"), (7, "pato_0000384"), (8, "literal_unknown"),
    (9, "available"), (10, "unavailable"), (11, "observed_field_absent"),
    (12, "source_5"), (13, "source_7"),
    (14, "pato_2023_female_descendant"), (15, "pato_2023_male_descendant"),
    (16, "pato_2025_female_nonobsolete"), (17, "pato_2025_male_nonobsolete"),
    (18, "declared_profile_complete"),
    (20, "field_allow"), (21, "field_deny"),
)
_DECLARED_ATOMS = frozenset(number for number, _ in ATOMS)
ALLOW_GOAL, DENY_GOAL = 20, 21
# Original ordered rule IDs are the positions in this tuple.
RULES = (
    (20, (1, 3, 6, 9, 12, 14, 18)),
    (20, (1, 3, 7, 9, 12, 15, 18)),
    (20, (1, 3, 8, 10, 12, 18)),
    (21, (1, 3, 11, 12, 18)),
    (20, (2, 3, 5, 6, 9, 13, 16, 18)),
    (21, (2, 3, 4, 6, 9, 13, 16, 18)),
    (20, (2, 3, 7, 9, 13, 17, 18)),
    (20, (2, 3, 8, 10, 13, 18)),
    (21, (2, 3, 11, 13, 18)),
)
MODES = ("whole", "cone", "suspended")


class Presence(Enum):
    PRESENT = "present"
    ABSENT = "observed_absent"
    UNOBSERVED = "unobserved"


class Availability(Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    UNASSESSED = "unassessed"


@dataclass(frozen=True)
class FieldInput:
    schema: str
    tissue: str
    organism: str | None
    presence: Presence
    value: str | None
    availability: Availability
    profile_complete: bool


@dataclass(frozen=True)
class Evidence:
    status: str
    certificate: tuple[int, ...] | frozenset[int]


@dataclass(frozen=True)
class Decision:
    status: str
    reason: str
    used: int
    # Exact canonical bytes, not merely a caller-supplied version label.
    binding: bytes | None = None
    allow: Evidence | None = None
    deny: Evidence | None = None


def _compile(case):
    """Return ((allow_query, deny_query), binding); reject outside the profile.

    A missing organism is unobserved, never the "otherwise" branch. For tissue,
    male and explicit unavailable-unknown are permitted in both organism
    branches of 7.1.0, so these local conclusions need not infer an organism.
    Only observed absence, not unobserved retrieval, licenses the missing-field
    violation in this profile. Unsupported terms and other tissues are not
    assessed here, regardless of what the full schema says about them.
    """
    if type(case) is not FieldInput:
        raise ValueError("input type")
    if type(case.schema) is not str or case.schema not in ("5.2.0", "7.1.0"):
        raise ValueError("unsupported schema")
    if type(case.tissue) is not str or case.tissue != "tissue":
        raise ValueError("unsupported tissue type")
    if (case.organism is not None and
            (type(case.organism) is not str or
             case.organism not in ("NCBITaxon:6239", "NCBITaxon:9606"))):
        raise ValueError("unsupported organism")
    if type(case.presence) is not Presence or type(case.availability) is not Availability:
        raise ValueError("field state type")
    if type(case.profile_complete) is not bool:
        raise ValueError("completeness type")
    if not case.profile_complete:
        raise ValueError("profile completeness not declared")
    if case.presence is Presence.PRESENT:
        if type(case.value) is not str or case.value not in (
                "PATO:0000383", "PATO:0000384", "unknown"):
            raise ValueError("unsupported present value")
        if ((case.value == "unknown" and case.availability is Availability.AVAILABLE)
                or (case.value != "unknown" and
                    case.availability is Availability.UNAVAILABLE)):
            raise ValueError("contradictory availability")
    elif case.value is not None or case.availability is not Availability.UNASSESSED:
        raise ValueError("inconsistent absence/unobserved input")

    v5 = case.schema == "5.2.0"
    facts = {1, 3, 12, 14, 15, 18} if v5 else {2, 3, 13, 16, 17, 18}
    if case.organism is not None:
        facts.add({"NCBITaxon:6239": 4, "NCBITaxon:9606": 5}[case.organism])
    if case.presence is Presence.PRESENT:
        facts.add({"PATO:0000383": 6, "PATO:0000384": 7, "unknown": 8}[case.value])
        if case.availability is Availability.AVAILABLE:
            facts.add(9)
        elif case.availability is Availability.UNAVAILABLE:
            facts.add(10)
    elif case.presence is Presence.ABSENT:
        facts.add(11)
    facts = frozenset(facts)
    binding = json.dumps(
        (PROFILE, SOURCES[0 if v5 else 1], ATOMS, RULES,
         (case.schema, case.tissue, case.organism, case.presence.value,
          case.value, case.availability.value, case.profile_complete),
         tuple(sorted(facts)), (ALLOW_GOAL, DENY_GOAL)),
        separators=(",", ":"), ensure_ascii=True,
    ).encode("ascii")
    return (Query(facts, RULES, ALLOW_GOAL), Query(facts, RULES, DENY_GOAL)), binding


def _status(allow, deny):
    if (allow, deny) == ("VERIFIED", "NONDERIVED"):
        return "ALLOW"
    if (allow, deny) == ("NONDERIVED", "VERIFIED"):
        return "DENY"
    return "UNKNOWN"


def _unknown(reason, used=0, binding=None):
    # No partial or stale evidence is exported on an undecided result.
    return Decision("UNKNOWN", reason, used, binding)


def _cap(cap):
    if type(cap) is not int or cap < 0:
        raise ValueError("nonnegative integer work budget required")


def evaluate(case, cap, *, mode="whole"):
    """Run ALLOW then DENY on the same finite ground input and shared cap."""
    _cap(cap)
    if type(mode) is not str or mode not in MODES:
        raise ValueError("unknown mode")
    try:
        queries, binding = _compile(case)
    except ValueError as exc:
        return _unknown("scope: " + str(exc))
    arms, used = [], 0
    for query in queries:
        arm = run_horn_original_arm(query, cap - used, mode=mode)
        used += arm.used
        arms.append(arm)
    allow, deny = arms
    status = _status(allow.status, deny.status)
    if status == "UNKNOWN":
        return _unknown("goals: " + allow.status + "/" + deny.status, used, binding)
    allow_evidence = Evidence(allow.status, allow.certificate)
    deny_evidence = Evidence(deny.status, deny.certificate)
    if not _evidence_shape(allow_evidence) or not _evidence_shape(deny_evidence):
        return _unknown("evidence outside finite profile", used, binding)
    return Decision(status, "", used, binding, allow_evidence, deny_evidence)


def _evidence_shape(evidence):
    """Bound exported proof IDs and cut members to the declared finite profile.

    This adapter deliberately does not export redundant proofs longer than the
    original rule list, or blocking atoms outside its dictionary. The original
    checker still validates the proof or complete cut itself. Check container
    size before inspecting members; this is small fixed-size input validation,
    not part of the metered Horn search/check.
    """
    if type(evidence) is not Evidence or type(evidence.status) is not str:
        return False
    cert = evidence.certificate
    if evidence.status == "VERIFIED":
        return (type(cert) is tuple and len(cert) <= len(RULES)
                and all(type(i) is int and 0 <= i < len(RULES) for i in cert))
    if evidence.status == "NONDERIVED":
        return (type(cert) is frozenset and len(cert) <= len(_DECLARED_ATOMS)
                and all(type(atom) is int and atom in _DECLARED_ATOMS for atom in cert))
    return False


def recheck(case, receipt, cap):
    """Reconstruct trusted expected input and check both original certificates.

    The binding is not a signature or issuance/custody attestation: valid
    evidence from another receipt may be re-presented for exactly the expected
    Query. The receipt is not an admission, authorization, measurement, or
    trusted historical cost record. Returned used counts only this check. No prior
    state, proof search index, or caller-supplied Query is reused.
    """
    _cap(cap)
    try:
        queries, binding = _compile(case)
    except ValueError as exc:
        return _unknown("scope: " + str(exc))
    if (type(receipt) is not Decision or type(receipt.binding) is not bytes
            or receipt.binding != binding or type(receipt.status) is not str
            or receipt.status not in ("ALLOW", "DENY")
            or not _evidence_shape(receipt.allow) or not _evidence_shape(receipt.deny)
            or _status(receipt.allow.status, receipt.deny.status) != receipt.status):
        return _unknown("receipt binding or shape", binding=binding)
    statuses, used = [], 0
    for query, evidence in zip(queries, (receipt.allow, receipt.deny), strict=True):
        status, ticks = check_original(query, evidence.status == "VERIFIED",
                                       evidence.certificate, cap - used)
        used += ticks
        statuses.append(status)
    if (tuple(statuses) != (receipt.allow.status, receipt.deny.status)
            or _status(*statuses) != receipt.status):
        return _unknown("recheck: " + "/".join(statuses), used, binding)
    return Decision(receipt.status, "", used, binding, receipt.allow, receipt.deny)
