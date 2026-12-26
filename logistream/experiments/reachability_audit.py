"""Optional batch verification away from the shortcut index and row cache."""
import json

from logistream.experiments.checked_rows import SharedMemory


def verify_batch(history, trusted_tip, claims):
    """Check (trusted query, candidate Evidence) pairs for one pinned ledger.

    Inputs are the trusted writer's immutable raw records and an independently
    selected tip. Replay once per batch. Never read the producer's live indexes.
    """
    if type(trusted_tip) is not bytes:
        return False
    reference = SharedMemory()
    for raw in history:
        slot, fact = json.loads(raw)
        reference.update(slot, None if fact is None else tuple(fact))
        if reference.history[-1] != raw:
            return False
    if reference.tip != trusted_tip:
        return False
    for query, answer in claims:
        if (type(query) is not tuple or len(query) != 2
                or any(type(v) is not int for v in query)
                or not reference.check_evidence(answer, query)):
            return False
    return True
