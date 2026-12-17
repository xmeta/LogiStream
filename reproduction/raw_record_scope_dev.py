"""Fixed synthetic candidate references; not an access-control or storage API."""
from dataclasses import dataclass, replace
from hashlib import sha256
import json

from logistream.core.ledger import GENESIS, encode
from reproduction.raw_record_dev import CODECS, pack, restore


@dataclass(frozen=True)
class ScopedBlock:
    scope: tuple
    codec: str
    block: object


def _positive_id(rid):
    if type(rid) is not int or rid <= 0:
        raise ValueError("invalid occurrence ID")


def _label(label):
    if type(label) is not str or not label.strip():
        raise ValueError("invalid synthetic scope label")
    if any(0xD800 <= ord(char) <= 0xDFFF for char in label):
        raise ValueError("synthetic scope label requires Unicode scalar values")


class DerivedReferences:
    def __init__(self, ledger, tip, scopes, codec):
        # All arguments here come from the trusted synthetic fixture.
        if type(codec) is not str or codec not in CODECS:
            raise ValueError("unsupported codec")
        self.ledger, self.codec = ledger, codec
        self.refs, self.blocks = {}, {}
        rows = tuple(scopes)
        for rid, acl, retention in rows:
            _positive_id(rid)
            _label(acl)
            _label(retention)
        for rid, acl, retention in rows:
            if rid in self.refs:
                raise ValueError("duplicate occurrence")
            _, records, digest = ledger.read(tip, rid)
            previous = ledger.read(tip, rid - 1)[2] if rid > 1 else GENESIS
            payload, encoded = encode(previous, records[-1])
            if digest != encoded or records[-1].status != "REPORTED":
                raise ValueError("not a pinned report")
            raw = payload.encode("utf-8")
            content = sha256(raw).hexdigest()
            binding = json.dumps({
                "id": [rid, digest], "schema": "dev-parents-v1",
                "acl": acl, "retention": retention, "content_sha256": content,
            }, sort_keys=True, separators=(",", ":")).encode("ascii")
            # Scope is part of the key, never selected by the candidate.
            # Exact raw bytes disambiguate digest collisions in this fixture.
            key = (acl, retention, codec, content, len(raw), raw)
            self.refs[rid] = (key, (binding, raw))

    def publish(self, rid):
        _positive_id(rid)
        key, original = self.refs[rid]
        if key not in self.blocks:
            self.blocks[key] = ScopedBlock(key[:2], self.codec,
                                           replace(pack(original, self.codec), binding=b""))

    def observe(self, rid, budget):
        try:
            _positive_id(rid)
        except ValueError:
            return None
        entry = self.refs.get(rid)
        if entry is None:
            return None
        key, original = entry
        slot = self.blocks.get(key)
        if (type(slot) is not ScopedBlock or type(slot.scope) is not tuple
                or len(slot.scope) != 2 or any(type(x) is not str for x in slot.scope)
                or slot.scope != key[:2]
                or type(slot.codec) is not str or slot.codec != self.codec):
            return None
        # Only share encoded payload; preserve occurrence-specific witness.
        try:
            return restore(replace(slot.block, binding=original[0]), original,
                           self.codec, budget)
        except (ValueError, TypeError):
            return None

    def withdraw(self, tip, rid):
        _positive_id(rid)
        _, rows, _ = self.ledger.read(tip)
        latest = next((row for row in reversed(rows) if row.ref == rid), None)
        if latest is None or latest.status != "RETRACT":
            raise ValueError("no withdrawal in the pinned history")
        # Only unlink the derived occurrence; no purge, physical GC or deny.
        del self.refs[rid]
