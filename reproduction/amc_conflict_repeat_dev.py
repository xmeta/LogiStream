"""One finite UTC coherence probe, never a publisher."""
from dataclasses import replace
from datetime import date
from weakref import ReferenceType
from logistream.core import amc, gkr, gkr_replay
from reproduction.amc_condition_replay_dev import _profile_record

D0, D1 = date(2026, 1, 1), date(2026, 1, 2)
CUTS = tuple(gkr.Query("synthetic", "response_b", D0, k, gkr.Context("UTC"))
             for k in (D0, D1))
IDS = frozenset(("kept", "contra", "withdraw"))
PROFILE = "amc-conflict-repeat/1"
EXTRA = "contra-copy"


def restore(rows):
    store = gkr.Store()
    for r in rows:
        store.append(replace(r))
    return store


def c1(raw):
    return tuple(reversed(raw[:-1])) + (raw[-1],)


def c2(first):
    # Materialize append order independently of presentation order.
    return tuple(sorted(first, key=lambda row: (row.known_at, row.rid != "kept", row.rid)))


def _qualified(rows):
    return (type(rows) is tuple and 1 <= len(rows) <= 4
            and all(_profile_record(r) and r.entity == "synthetic" and r.evidence == "same-source"
                    and r.rid in (IDS | {EXTRA}) for r in rows)
            and len({r.rid for r in rows}) == len(rows)
            and all((type(r) is gkr.Fact and r.attribute == "response_b" and r.known_at == D0
                     and r.valid_from == D0 and r.valid_to is None and
                     (r.rid, r.value, r.status) in
                     (("kept", "NO_RESPONSE", "Observed"), ("contra", "UNOBSERVED", "Unknown"),
                      (EXTRA, "UNOBSERVED", "Unknown")))
                    or (type(r) is gkr.Retraction and r.rid == "withdraw" and r.target == "contra"
                        and r.known_at == D1 and r.status == "Observed") for r in rows))


def _answers(store, pin):
    answers = []
    for q in CUTS:
        receipt = gkr_replay.bind(store, pin, q, 20)
        if receipt is None:
            return None
        result = gkr_replay.replay(store, pin, q, 20, receipt)
        if result is None:
            return None
        answers.append(result)
    return tuple(answers)


def compare(source, pin, first, job):
    """Tuple of disposition and answers; READY is not an AMC commit."""
    if (type(source) is not gkr.Store or type(pin) is not gkr_replay.Snapshot
            or type(pin.owner) is not ReferenceType or pin.owner() is not source
            or type(source.log) is not list or len(source.log) not in (3, 4)):
        return "UNKNOWN", ()
    original = tuple(source.log)
    if not _qualified(original) or not IDS <= {r.rid for r in original}:
        return "UNKNOWN", ()
    expected = {row.rid: row for row in original}
    baseline = _answers(source, pin)
    if baseline is None:
        return "UNKNOWN", ()
    if (type(job) is not amc.Job or job.state is not amc.State.VALIDATED
            or job.manifest.operation != "equivalence-transform"
            or job.manifest.policy_version != "fixed" or job.manifest.operator_version != "probe"
            or job.base != amc.BaseSnapshot.of(expected, len(original))
            or len(job.candidate.items) != 1 or job.candidate.retires):
        return "ORIGINAL", baseline
    item = job.candidate.items[0]
    if (item.item_id != "response_b" or frozenset(item.sources) != expected.keys()
            or item.epistemic != "Unknown" or item.tier is not amc.Tier.STRUCTURED
            or item.guarantee is not amc.Guarantee.EQUIVALENCE or item.rationale != PROFILE):
        return "ORIGINAL", baseline
    def agrees(rows):
        if (not _qualified(rows) or {r.rid: r for r in rows} != expected
                or tuple(r.known_at for r in rows) != tuple(sorted(r.known_at for r in rows))):
            return False
        rebuilt = restore(rows)
        return _answers(rebuilt, gkr_replay.pin(rebuilt)) == baseline

    # C2 sees only actual C1 data. A malformed or changed C1 never reaches C2.
    if not agrees(first) or not agrees(c2(first)):
        return "ORIGINAL", baseline
    return "READY", baseline
