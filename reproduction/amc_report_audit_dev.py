"""#98 synthetic UTC seat counts. Evidence is a declared direct root ID here only."""
from dataclasses import dataclass

from logistream.core.gkr import Fact, Retraction, Store
from logistream.core.gkr_replay import BoundResult, bind


@dataclass(frozen=True)
class Audit:
    bound: BoundResult  # existing GKR answer, not an audit endorsement
    reports: tuple     # active (record, declared root, value), including suspect copies
    withdrawals: tuple  # (target, withdrawal, evidence)
    unresolved: tuple  # active IDs without a live matching original
    conflict: bool     # disagreeing reports, not a judgment of truth

    @property
    def origins(self):
        """Distinct resolved labels, not independent observations."""
        return frozenset(root for rid, root, _ in self.reports if rid not in self.unresolved)


def audit(store, snapshot, query):
    """One quiescent local Store. None = unsupported or stale, never 'clean'."""
    if type(store) is not Store or type(store.log) is not list or len(store.log) > 64:
        return None
    bound = bind(store, snapshot, query, 128)
    if (bound is None or query.context.tz != "UTC" or query.attribute != "seat_count"
            or query.t_valid > query.t_known):
        return None
    reports, roots, withdrawn, unresolved = [], {}, [], set()
    for row in store.log:
        if row.known_at > query.t_known:
            break
        if row.tz != "UTC":
            return None
        if type(row) is Retraction and row.status == "Observed":
            if row.entity == query.entity:
                withdrawn.append((row.target, row.rid, row.evidence))
            continue
        if (type(row) is not Fact or row.kind != "DynamicObservation"
                or row.status != "Reported" or row.attribute != "seat_count"
                or type(row.value) is not int or row.value < 0):
            return None
        if row.entity != query.entity:
            continue
        # Originals self-label; copies must cite an earlier original directly.
        claim = row.valid_from, row.valid_to, row.value
        if row.rid == row.evidence:
            roots[row.rid] = claim
        elif roots.get(row.evidence) != claim:
            unresolved.add(row.rid)
        if row.valid_from <= query.t_valid and (row.valid_to is None or query.t_valid < row.valid_to):
            reports.append((row.rid, row.evidence, row.value))
    removed = {target for target, _, _ in withdrawn}
    active = tuple(r for r in reports if r[0] not in removed)
    suspect = tuple(r for r, root, _ in active if root in removed or r in unresolved)
    return Audit(bound, active, tuple(withdrawn), suspect, len({r[2] for r in active}) > 1)
