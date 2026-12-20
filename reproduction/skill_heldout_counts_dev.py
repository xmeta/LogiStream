"""Synthetic held-out reporting; declared units are not independent samples."""
from collections import Counter

from reproduction import skill_heldout_applicability_dev as _d

__all__ = ["assess_with_counts"]

_COMPARED = frozenset({"QUALIFIED_LOCAL_CASE", "FAIL_POSTCONDITION"})
_KNOWN = _COMPARED | {
    "UNKNOWN_TRAINING_FAMILY", "UNKNOWN_NOT_HELDOUT", "NOT_APPLICABLE",
    "UNKNOWN_NOT_OBSERVED", "UNKNOWN_EVIDENCE_BINDING", "OBSERVED_OPERATION_MISMATCH",
}


def assess_with_counts(job, plan, observed):
    """Run the existing assessor once, then count its same-plan results."""
    assessment = _d.assess(job, plan, observed)
    rows = assessment.rows
    slots = tuple(case.slot for case in plan.cases)
    if type(rows) is not tuple or len(rows) != len(slots):
        raise ValueError("assessment row count differs from the frozen plan")
    if len(set(slots)) != len(slots):
        raise ValueError("duplicate slot in frozen plan")
    keys = set()
    compared_keys = set()
    statuses = Counter()
    compared = 0
    for case, row in zip(plan.cases, rows):
        if type(row) is not tuple or len(row) != 2:
            raise ValueError("invalid assessment row")
        slot, status = row
        if slot != case.slot or type(status) is not str or status not in _KNOWN:
            raise ValueError("invalid assessment slot or state")
        key = (case.source, case.family, case.n, case.limit, case.expected)
        keys.add(key)
        statuses[status] += 1
        if status in _COMPARED:
            compared += 1
            compared_keys.add(key)
    if type(assessment.comparisons) is not int or assessment.comparisons != compared:
        raise ValueError("inconsistent assessment comparison count")
    return assessment, {
        "planned_slots": len(slots),
        "compared_slots": compared,
        "planned_declared_units": len(keys),
        "compared_declared_units": len(compared_keys),
        "slot_status_counts": dict(statuses),
    }
