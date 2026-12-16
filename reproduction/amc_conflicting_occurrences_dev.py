"""Bounded #96 comparison of two real in-memory GKR histories."""
from enum import Enum

from logistream.core import amc, gkr, gkr_replay
from reproduction import amc_condition_replay_dev as dev


PROFILE = "amc-conflicting-occurrences/1"


class Result(Enum):
    MATCH = "completed A and active B conflict occurrences match"
    MISMATCH = "derived history or its AMC mapping differs"
    NO_B_RECORD = "no eligible B occurrence in the trusted prefix"
    NO_B_CONFLICT = "trusted B has eligible records but no active conflict"
    UNCHECKABLE = "history, profile or replay cannot be checked"


def _bounded_store(store):
    return (type(store) is gkr.Store and type(store.log) is list
            and len(store.log) <= dev.MAX_ROWS)


def _inspect(store, pin, a, b, budget):
    if any(type(r) is not gkr.Fact or not dev._profile_record(r)
                   or not any((r.entity, r.attribute) == (q.entity, q.attribute)
                              for q in (a, b)) for r in store.log):
        return None
    raw = tuple(store.log)
    origins = {r.rid: dev.origin(i, r) for i, r in enumerate(raw, 1)}

    def evaluate(q):
        ids = tuple(r.rid for r in raw if (r.entity, r.attribute) == (q.entity, q.attribute)
                    and r.known_at <= q.t_known and r.valid_from <= q.t_valid
                    and (r.valid_to is None or q.t_valid < r.valid_to))
        states = {dev._observation(r) for r in raw if r.rid in ids}
        bound = gkr_replay.bind(store, pin, q, budget)
        if bound is None:
            return None
        actual = bound.result
        if len(states) == 1:
            state = next(iter(states))
            if dev._matches(bound, state, set(ids)):
                return state, ids
        else:
            reason = (f"conflicting {q.attribute}: " + ", ".join(sorted(ids)) if ids else
                      f"no {q.attribute} known for {q.t_valid.isoformat()}")
            if (actual.status == gkr.UNKNOWN and actual.reason == reason
                    and actual.value is None and not (actual.rule or actual.deps or actual.assumptions)):
                return ("conflict" if ids else "absent"), ids
        return None

    av, bv = evaluate(a), evaluate(b)
    current = gkr_replay.pin(store)
    if (av is None or bv is None or current is None or type(pin) is not gkr_replay.Snapshot
            or current.contents != pin.contents):
        return None
    return av, bv, origins


def check(trusted, trusted_pin, derived, a, b, budget, job):
    """Check the actual reconstructed derived Store, not a candidate's claims.

    Callers supply distinct quiescent Stores built through Store.append.
    A shared log is not a reconstruction; cardinality is checked before pins."""
    if (not dev._query(a) or not dev._query(b) or a.entity != b.entity
            or a.attribute != "response_a" or b.attribute != "response_b"
            or (a.t_valid, a.t_known) != (b.t_valid, b.t_known)
            or type(budget) is not int or not 0 <= budget <= dev.MAX_SCAN
            or not _bounded_store(trusted) or not _bounded_store(derived)
            or trusted is derived or trusted.log is derived.log):
        return Result.UNCHECKABLE
    source = _inspect(trusted, trusted_pin, a, b, budget)
    if source is None or source[0][0] is not dev.Observation.NO_RESPONSE:
        return Result.UNCHECKABLE
    if source[1][0] == "absent":
        return Result.NO_B_RECORD
    if source[1][0] != "conflict":
        return Result.NO_B_CONFLICT
    copy = _inspect(derived, gkr_replay.pin(derived), a, b, budget)
    if copy is None:
        return Result.UNCHECKABLE
    if source != copy:
        return Result.MISMATCH

    if (type(job) is not amc.Job or job.state is not amc.State.VALIDATED
            or job.base != amc.BaseSnapshot.of(source[2], len(source[2]))
            or job.manifest.operation != "equivalence-transform" or job.candidate.retires):
        return Result.MISMATCH
    items = {i.item_id: i for i in job.candidate.items}
    if set(items) != {"response_a", "response_b"}:
        return Result.MISMATCH
    for key, (_, ids) in zip(("response_a", "response_b"), copy[:2], strict=True):
        item = items[key]
        if (item.tier is not amc.Tier.STRUCTURED or item.guarantee is not amc.Guarantee.EQUIVALENCE
                or item.epistemic != "Unknown" or item.rationale != PROFILE or item.sources != ids):
            return Result.MISMATCH
    return Result.MATCH
