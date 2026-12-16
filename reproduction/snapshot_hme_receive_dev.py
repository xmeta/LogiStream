"""Fixed #358 causal trace over existing single-owner development interfaces."""
from logistream.core.snapshot_txn import admit, retract
from reproduction.hme_catchup_dev import Catchup, address
from reproduction.snapshot_visibility_handoff_dev import VisibleSnapshotHandoff

_EDGE = ("a", "b")
_SOURCE_ID = 1


class CatchupSnapshotHandoff(VisibleSnapshotHandoff):
    """One store, native receiver and HME projection; caller serializes everything."""

    def __init__(self, store, tip, ceiling):
        super().__init__(store, tip, ceiling)
        self._hme = Catchup(store.ledger)
        self._route = None

    def versions(self):
        # Three separate observations, not a shared numeric generation.
        _snapshot, tip, epoch = self._co.current()
        return tip, epoch, self._store.current()

    def withdraw(self):
        return self._co.admit((retract(_EDGE, _SOURCE_ID, t=20),))

    def readmit(self):
        return self._co.admit((admit(_EDGE, _SOURCE_ID, t=21),))

    def deliver(self, position, record):
        return self._hme.deliver(self._co.tip, position, record)

    def read_hme(self):
        _snapshot, records, tip = self._store.ledger.read(self._co.tip)
        current = address(tip, len(records))
        return current, self._hme.read(tip, current, allowed=True, budget=2)

    def offer(self, request_id, allowance, *, route):
        if type(route) is not str or route not in ("strict", "hme"):
            raise ValueError("choose one fixed development route")
        key = super().offer(request_id, allowance)
        self._route = route
        return key

    def _visible_tip(self, reply):
        tip = super()._visible_tip(reply)
        if tip is None or self._route == "strict":
            return tip
        current, reading = self.read_hme()
        if (current.version.snapshot != tip or reading.status != "VERIFIED"
                or reading.candidate_used is not True or reading.supports != (_SOURCE_ID,)):
            return None
        return tip
