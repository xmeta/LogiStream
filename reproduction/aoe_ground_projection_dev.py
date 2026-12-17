"""Fixed #355 two-node development flow, not a plan language."""
from fractions import Fraction

from logistream.core.ledger import parse
from logistream.core.reasoning_transaction import Coordinator
from reproduction.aoe_direct_settlement_dev import DirectParent
from reproduction.proof_evidence import Estimate, Identity, project


_QUERY = "ancestor(a,b)"
_ATOM = parse("parent(a,b)", "parent")
_TIME = 7
_MODEL = "synthetic-two-node"
_RANGE = (Fraction(2, 5), Fraction(3, 5))


class LocalGroundProjection:
    """Trusted serial owner; only opaque keys and genuine outcomes travel."""

    def __init__(self, ledger, tip, ceiling):
        self._ledger = ledger
        self._co = Coordinator(ledger, tip)
        self._parent = DirectParent(self._co, ceiling)

    def offer(self, request_id, allowance):
        return self._parent.offer(_QUERY, request_id, allowance)

    def call(self, key, *, cancel_after_run=False):
        return self._parent.call(key, cancel_after_run=cancel_after_run)

    def receive(self, key, outcome):
        status, published = self._parent.receive(key, outcome)
        if status != "FORWARDED":
            return status, None
        _, tip, epoch = self._co.current()
        answer = published.answer
        if ((published.tip, published.epoch) != (tip, epoch) or answer.tip != tip
                or answer.query != parse(_QUERY, "ancestor") or answer.status != "VERIFIED"):
            return "UNKNOWN", None
        return _project_fixed(self._ledger, tip, answer)


def _project_fixed(ledger, tip, answer):
    """The fixed dev projection, after the caller has checked its own handoff."""
    estimate = Estimate(tip, 1, Identity(_ATOM, _TIME, _MODEL), _RANGE)
    # The downstream checker independently rechecks the proof and source pin.
    projected = project(ledger, tip, _QUERY, (answer,), (estimate,), _TIME, _MODEL)
    if type(projected) is not dict or projected.get("status") != "OK":
        return "UNKNOWN", None
    return "PROJECTED", projected
