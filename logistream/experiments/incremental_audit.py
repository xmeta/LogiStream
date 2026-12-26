"""Stateful verifier for one trusted, append-only stream of integer facts."""
import json

from logistream.experiments.versioned_rows import VersionedMemory


class IncrementalAudit:
    """Advance from a pinned tip. Rebuild from genesis after an interrupted write.

    Single writer, no concurrent reads. Only the verifier owns the indexes.
    A failed claim never rolls back an already authenticated ledger update.
    """

    def __init__(self, *, retain=False):
        self._reference = VersionedMemory("fifo" if retain else "flush")
        self._ready = True

    @property
    def counts(self):
        return self._reference.builds, self._reference.reused

    def advance(self, base_tip, records, trusted_tip):
        ref = self._reference
        if (not self._ready or type(base_tip) is not bytes or base_tip != ref.tip
                or type(trusted_tip) is not bytes or len(trusted_tip) != 32):
            return False
        # Invalidate before consuming the iterator, including on interruption.
        self._ready = False
        try:
            for raw in records:
                if type(raw) is not bytes:
                    return False
                slot, fact = json.loads(raw)
                if type(slot) is not int:
                    return False
                if fact is not None:
                    if (type(fact) is not list or len(fact) != 3
                            or type(fact[0]) is not bool
                            or type(fact[1]) is not int or type(fact[2]) is not int):
                        return False
                    fact = tuple(fact)
                ref.update(slot, fact)
                if ref.history[-1] != raw:
                    return False
        except (ValueError, TypeError, RecursionError):
            return False
        self._ready = ref.tip == trusted_tip
        return self._ready

    def verify(self, trusted_tip, claims):
        if (not self._ready or type(trusted_tip) is not bytes
                or self._reference.tip != trusted_tip):
            return False
        for query, answer in claims:
            if (type(query) is not tuple or len(query) != 2
                    or any(type(v) is not int for v in query)
                    or not self._reference.check_evidence(answer, query)):
                return False
        return True
