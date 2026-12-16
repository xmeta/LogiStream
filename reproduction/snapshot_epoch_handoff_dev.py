"""Serial synthetic handoff guard for a single real #99/#56 Ledger."""
from logistream.core.reasoning_transaction import Coordinator
from logistream.core.snapshot_txn import SnapshotStore
from reproduction.aoe_direct_settlement_dev import DirectParent


class SnapshotHandoff:
    """The sole caller owns the store lifecycle and serializes all operations."""

    def __init__(self, store, tip, ceiling):
        if type(store) is not SnapshotStore:
            raise TypeError("expected the fixture store")
        self._store = store
        self._parent = DirectParent(Coordinator(store.ledger, tip), ceiling)
        self._waiting = None
        self._publication = None
        self._reply = None

    def balance(self):
        return self._parent.balance()

    def offer(self, query, request_id, allowance):
        if self._waiting is not None:
            raise ValueError("one outstanding handoff only")
        publication = self._store.current()
        if not publication[0]:
            raise ValueError("no current published snapshot")
        key = self._parent.offer(query, request_id, allowance)
        self._waiting, self._publication, self._reply = key, publication, None
        return key

    def call(self, key):
        if key is not self._waiting or key is None:
            raise ValueError("not the live receiver")
        if self._reply is not None:
            raise ValueError("handoff already called")
        self._reply = self._parent.call(key)
        return self._reply

    def receive(self, key, reply):
        if key is not self._waiting or reply is not self._reply or reply is None:
            return "REJECTED", None
        if self._store.current() != self._publication:
            self._parent.retire(key)
        result = self._parent.receive(key, reply)
        self._waiting, self._publication, self._reply = None, None, None
        return result
