"""One serial synthetic #389 fallback; budget is native #56 rule_visits only."""
from logistream.core.ledger import parse
from reproduction.hme_catchup_dev import address
from reproduction.snapshot_hme_receive_dev import CatchupSnapshotHandoff

_TARGET = parse("parent(a,b)", "parent")
_ALLOWANCE = 4


class _ObservedHandoff(CatchupSnapshotHandoff):
    """Observe the actual read invoked only after the inherited visibility check."""

    def __init__(self, store, tip, ceiling):
        super().__init__(store, tip, ceiling)
        self.read_event = None
        self.position = 0
        self.recording = False

    def deliver(self, position, record):
        result = super().deliver(position, record)
        if result == "applied":
            self.position = position
        return result

    def read_hme(self):
        result = super().read_hme()
        if self.recording:
            self.read_event = result
        return result


class LocalFallback:
    """The sole caller owns the real store, route, scope and authorization."""
    def __init__(self, store, tip, ceiling, *, hme, strict):
        self._owner = _ObservedHandoff(store, tip, ceiling)
        self._store = store
        self._live = None
        self._used = set()
        self._epoch = 0
        self._permissions = None
        self.authorize(hme=hme, strict=strict)
        self.native_calls = 0
        self.hme_reads = 0
        self.strict_attempts = 0

    def authorize(self, *, hme, strict):
        if type(hme) is not bool or type(strict) is not bool:
            raise ValueError("fixed local permissions")
        if self._permissions != (hme, strict):
            self._permissions = hme, strict
            self._epoch += 1

    def _pins(self):
        return self._epoch, self._store._policy_seq(), self._owner.versions()

    def balance(self):
        return self._owner.balance()

    def deliver(self, position, record):
        return self._owner.deliver(position, record)

    def begin(self, request):
        if (type(request) is not str or request in self._used or self._live is not None
                or not self._permissions[0]):
            raise ValueError("no HME request")
        pins = self._pins()
        key = self._owner.offer(request, _ALLOWANCE, route="hme")
        self._used.add(request)
        self._live = request, key, pins
        self.native_calls += 1
        return key, self._owner.call(key)

    def _known_gap(self, pins):
        observed = self._owner.read_event
        if observed is None:
            return False
        tip, _, _ = pins[2]
        _, rows, actual = self._store.ledger.read(tip)
        position = self._owner.position
        current, reading = observed
        if (actual != tip or current != address(tip, len(rows))
                or not 0 <= position < len(rows)
                or reading.status != "VERIFIED" or reading.candidate_used is not False
                or reading.supports != (1,)):
            return False
        # The sole permitted delivery evidence is one real report applied,
        # and then exactly its native admission not delivered on this owner.
        return (position == 1 and len(rows) == 2
                and parse(rows[0].raw, "parent") == parse(rows[1].raw, "parent") == _TARGET
                and rows[0].status == "REPORTED" and rows[1].status == "ADMIT"
                and rows[1].ref == 1)

    def receive(self, key, reply, *, cancel=False):
        owner = self._owner
        if self._live is None or key is not self._live[1] or not owner._matches(key, reply):
            return "REJECTED"
        request, _, pins = self._live
        self._live = None  # consume before any routing or work
        before = self.balance()
        if cancel is not False or not self._permissions[0] or self._pins() != pins:
            status, _ = owner._finish(key, reply, retire=True)
            return status
        owner.read_event = None
        owner.recording = True
        try:
            status = owner.receive(key, reply)
        finally:
            owner.recording = False
        self.hme_reads += owner.read_event is not None
        if status != "RETIRED":
            return status
        after = self.balance()
        if (not self._permissions[1] or self._pins() != pins or after[2] < _ALLOWANCE
                or not (0 < after[0] - before[0] <= _ALLOWANCE)
                or before[1] - after[1] != _ALLOWANCE or not self._known_gap(pins)):
            return status
        strict_key = owner.offer(request, _ALLOWANCE, route="strict")
        self.strict_attempts += 1
        self.native_calls += 1
        strict_reply = owner.call(strict_key)
        if not self._permissions[1] or self._pins() != pins:
            status, _ = owner._finish(strict_key, strict_reply, retire=True)
            return status
        return owner.receive(strict_key, strict_reply)
