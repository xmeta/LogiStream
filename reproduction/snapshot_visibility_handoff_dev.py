"""Fixed #358 synthetic handoff. No runtime authorization or concurrency contract."""
from logistream.core.ledger import parse
from reproduction.aoe_ground_projection_dev import _ATOM, _QUERY, _TIME, _project_fixed
from reproduction.snapshot_epoch_handoff_dev import SnapshotHandoff

_ANCHOR = parse(_QUERY, "ancestor")
_SUBJECT = "public"
_SOURCE_ID = 1  # The fixed projection already pins this original-record ID.


class VisibleSnapshotHandoff(SnapshotHandoff):
    """One #381 receiver and one store; expose only the final disposition."""

    def offer(self, request_id, allowance):
        return super().offer(_QUERY, request_id, allowance)

    def _visible_tip(self, reply):
        # Receipt origin was established before consulting it. The native
        # receiver will still independently check native version and settle.
        publication = self._store.current()
        if publication != self._publication:
            return None
        published = reply.published
        if reply.status != "PUBLISHED" or published is None:
            return None
        snapshot, tip, epoch = self._co.current()
        if (reply.tip, reply.epoch) != (tip, epoch) or (published.tip, published.epoch) != (tip, epoch):
            return None
        answer = published.answer
        if not answer.recheck(snapshot, tip, _QUERY):
            return None
        root, rule, refs = answer.proof[-1]
        if root != _ANCHOR or rule < 0 or len(refs) != 1:
            return None
        if answer.proof[refs[0]] != (_ATOM, -1, ()):
            return None
        # Rule proof leaves identify atoms, not record IDs. Only the bounded
        # one-original case can be bound; same-atom provenance ambiguity is refused.
        authoritative, events, observed_tip = self._store.ledger.read(tip)
        if observed_tip != tip or authoritative.identity != snapshot.identity:
            return None
        matching = [i for i, row in enumerate(events, 1)
                    if row.status in ("REPORTED", "OBSERVED")
                    and parse(row.raw, "parent") == _ATOM]
        if matching != [_SOURCE_ID] or events[_SOURCE_ID - 1].acquired != _TIME:
            return None
        visible = self._store.answer(publication[0], _QUERY, tip, principal=_SUBJECT)
        if (visible.status, visible.detail, visible.snapshot) != ("VERIFIED", str(_SOURCE_ID), publication[0]):
            return None
        return tip

    def receive(self, key, reply):
        if not self._matches(key, reply):
            return "REJECTED"
        try:
            tip = self._visible_tip(reply)
        except ValueError:
            tip = None
        status, published = self._finish(key, reply, retire=tip is None)
        if status != "FORWARDED":
            return status
        status, _ = _project_fixed(self._store.ledger, tip, published.answer)
        return status
