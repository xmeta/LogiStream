"""Fixed seat-count lineage, not independent evidence or an endorsement."""
from dataclasses import dataclass

from logistream.core.gkr import Fact, Retraction
from logistream.core.gkr_replay import replay
from reproduction.amc_report_audit_dev import Audit, audit


@dataclass(frozen=True)
class Trace:
    base: Audit
    lineage: tuple
    supported_roots: tuple


def trace(store, snapshot, query):
    base = audit(store, snapshot, query)
    if base is None:
        return None
    # The existing audit has already bounded and typed the whole known prefix.
    rows = [r for r in store.log if r.known_at <= query.t_known and r.entity == query.entity]
    facts = {r.rid: (i, r) for i, r in enumerate(rows) if type(r) is Fact}
    withdrawn = {r.target for r in rows if type(r) is Retraction}

    def claim(row):
        return (row.entity, row.attribute, row.value, row.valid_from, row.valid_to, row.tz)

    def chain(rid):
        expected_claim = claim(facts[rid][1])
        path = []
        while rid in facts and rid not in path and len(path) < 64:
            position, row = facts[rid]
            if claim(row) != expected_claim:
                break
            path.append(rid)
            parent = row.evidence
            if parent == rid:
                disposition = "RETIRED" if withdrawn.intersection(path) else "SUPPORTED"
                return rid, tuple(path), disposition
            if parent not in facts or facts[parent][0] >= position:
                break
            rid = parent
        return None, tuple(path), "UNRESOLVED"

    lineage = tuple((rid, *chain(rid)) for rid, _, _ in base.reports)
    roots = tuple(sorted({root for _, root, _, status in lineage if status == "SUPPORTED"}))
    return Trace(base, lineage, roots)


def recheck(store, snapshot, query, candidate):
    if type(candidate) is not Trace:
        return None
    fresh = trace(store, snapshot, query)
    if fresh is None:
        return None
    if type(candidate.base) is not Audit:
        return None
    if replay(store, snapshot, query, 128, candidate.base.bound) is None:
        return None
    # Native replay above establishes the type-exact BoundResult binding.
    def same_typed(left, right):
        if type(left) is not type(right):
            return False
        if type(left) is tuple:
            return len(left) == len(right) and all(
                same_typed(a, b) for a, b in zip(left, right)
            )
        return left == right

    fields = ("reports", "withdrawals", "unresolved", "conflict")
    exact = all(same_typed(getattr(fresh.base, k), getattr(candidate.base, k)) for k in fields)
    if (exact and same_typed(fresh.lineage, candidate.lineage)
            and same_typed(fresh.supported_roots, candidate.supported_roots)):
        return fresh
    return None
