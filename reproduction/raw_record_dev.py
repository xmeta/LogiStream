"""#95: fixed synthetic #35 payloads only. No store, ACL engine or publication."""
from dataclasses import dataclass
from hashlib import sha256
import json
import zlib

from logistream.core.ledger import GENESIS, Record, encode, transition

CODECS = ("identity/1", "zlib/1")
LIMIT = 512  # bytes, per block, both packed and decoded


@dataclass(frozen=True)
class Block:
    binding: bytes
    codec: str
    length: int
    data: bytes


def originals():
    """Trusted dev side. The sidecar labels are not #35 fields or permissions."""
    history, active, tip = [], {}, GENESIS
    for n, record in enumerate((
        Record("parent(a,b)", "観測A", 1),
        Record("parent(a,b)", "観測B", 2),
        Record("parent(a,b)", "operator", 3, "ADMIT", 1),
        Record("parent(a,b)", "operator", 4, "RETRACT", 1),
    ), 1):
        transition(history, active, record)
        payload, tip = encode(tip, record)
        raw = payload.encode("utf-8")
        # One synthetic history; distinct logical identities even for equal facts.
        binding = json.dumps({
            "schema": "dev-parents-v1", "id": [n, tip],
            "acl": "dev-only", "retention": "keep",
            "content_sha256": sha256(raw).hexdigest(),
        }, sort_keys=True, separators=(",", ":")).encode("ascii")
        yield binding, raw


def pack(original, codec):
    binding, raw = original
    if type(codec) is not str or codec not in CODECS or not 0 < len(raw) <= LIMIT:
        raise ValueError("unsupported block")
    data = raw if codec == CODECS[0] else zlib.compress(raw, level=6)
    if len(data) > LIMIT:
        raise ValueError("packed limit")
    return Block(binding, codec, len(raw), data)


def restore(block, original, codec, budget):
    """Compare against the trusted original, never against a supplied hash alone."""
    binding, raw = original
    if (type(block) is not Block or type(block.binding) is not bytes or block.binding != binding
            or type(codec) is not str or codec not in CODECS
            or type(block.codec) is not str or block.codec != codec
            or type(block.length) is not int or not 0 < block.length == len(raw) <= LIMIT
            or type(block.data) is not bytes or not 0 < len(block.data) <= LIMIT
            or type(budget) is not int or not block.length <= budget <= LIMIT):
        raise ValueError("invalid manifest or budget")
    data = block.data
    if codec == CODECS[1]:
        decoder = zlib.decompressobj()
        try:
            data = decoder.decompress(data, block.length)
        except zlib.error as exc:
            raise ValueError("invalid stream") from exc
        if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
            raise ValueError("expected exactly one complete bounded stream")
    if data != raw:
        raise ValueError("payload mismatch")
    return block.binding, data


def report():
    rows = tuple(originals())
    sizes = {}
    for codec in CODECS:
        blocks = [pack(row, codec) for row in rows]
        for block, row in zip(blocks, rows):
            if restore(block, row, codec, len(row[1])) != row:
                raise ValueError("round trip")
        sizes[codec] = sum(len(b.data) for b in blocks)
    return {"events": len(rows), "payload_bytes": sizes,
            "binding_bytes_once": sum(len(b) for b, _ in rows),
            "zlib_runtime": zlib.ZLIB_RUNTIME_VERSION}


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True))
