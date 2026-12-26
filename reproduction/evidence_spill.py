"""Opt-in, serial, process-private receipt tiers for the finite r5 profile."""
from struct import Struct
from tempfile import TemporaryFile
from zlib import crc32

from reproduction.cellxgene_recheck_selector_dev import (
    RecheckSelector, _exact_key, native,
)

EMPTY = 255
SLOTS = 8
SIZE = 1280
HEADER = Struct("<BBBBH")
CRC = Struct("<I")


def tag(key):
    """Injective mixed-radix encoding on the supported, complete tissue profile."""
    if key is None:
        return EMPTY
    schema, tissue, organism, presence, value, availability, complete = key
    if tissue != "tissue" or not complete:
        return EMPTY
    try:
        code = ("5.2.0", "7.1.0").index(schema)
        code = 3 * code + (None, "NCBITaxon:6239", "NCBITaxon:9606").index(organism)
        code = 3 * code + tuple(native.Presence).index(presence)
        code = 4 * code + (None, "PATO:0000383", "PATO:0000384", "unknown").index(value)
        return 3 * code + tuple(native.Availability).index(availability)
    except ValueError:
        return EMPTY


def encode(code, receipt):
    positive, negative = receipt.allow, receipt.deny
    if receipt.status == "DENY":
        positive, negative = negative, positive
    proof = bytes(positive.certificate)
    cut = bytes(sorted(negative.certificate))
    header = HEADER.pack(code, receipt.status == "ALLOW", len(proof), len(cut), len(receipt.binding))
    body = header + proof + cut + receipt.binding
    if len(body) > SIZE - CRC.size:
        raise ValueError("slot overflow")
    body = body.ljust(SIZE - CRC.size, b"\0")
    return body + CRC.pack(crc32(body))


def decode(code, raw):
    # Integrity check for accidental damage only. No executable serialization.
    if len(raw) != SIZE or raw[0] != code or crc32(raw[:-CRC.size]) != CRC.unpack_from(raw, SIZE - CRC.size)[0]:
        return None
    _, allow, p, n, length = HEADER.unpack_from(raw)
    i = HEADER.size
    if allow > 1 or i + p + n + length > SIZE - CRC.size:
        return None
    proof = native.Evidence("VERIFIED", tuple(raw[i:i+p]))
    cut = native.Evidence("NONDERIVED", frozenset(raw[i+p:i+p+n]))
    binding = raw[i+p+n:i+p+n+length]
    # Historical cost is not imported. The selector charges the actual check.
    return native.Decision("ALLOW" if allow else "DENY", "", 0, binding,
                           proof if allow else cut, cut if allow else proof)


class Shelf:
    """Append newly generated evidence to a fixed-size circular file."""
    def __init__(self, indexed):
        self.directory = bytearray([EMPTY]) * SLOTS if indexed else None
        self.file = None
        self.count = self.cursor = self.reads = self.writes = self.errors = 0

    def clear(self):
        file, self.file = self.file, None
        self.count = self.cursor = 0
        if self.directory is not None:
            self.directory[:] = bytes([EMPTY]) * SLOTS
        if file is not None:
            try:
                file.close()
            except OSError:
                self.errors += 1

    def put(self, code, receipt):
        if code == EMPTY:
            return
        try:
            raw = encode(code, receipt)
            if self.file is None:
                self.file = TemporaryFile(buffering=0)
            self.file.seek(self.cursor * SIZE)
            if self.file.write(raw) != SIZE:
                raise OSError("short write")
            if self.directory is not None:
                self.directory[self.cursor] = code
            self.writes += 1
            self.cursor = (self.cursor + 1) % SLOTS
            self.count = min(self.count + 1, SLOTS)
        except (OSError, ValueError):
            self.errors += 1
            self.clear()

    def get(self, code):
        if code == EMPTY:
            return None
        for age in range(self.count):
            slot = (self.cursor - 1 - age) % SLOTS
            if self.directory is not None and self.directory[slot] != code:
                continue
            try:
                self.file.seek(slot * SIZE)
                raw = self.file.read(SIZE)
                self.reads += 1
                if len(raw) != SIZE:
                    raise OSError("short read")
            except (OSError, ValueError):
                self.errors += 1
                self.clear()
                return None
            if self.directory is not None or raw[0] == code:
                receipt = decode(code, raw)
                if receipt is None:
                    self.errors += 1
                    self.clear()
                return receipt
        return None


class Tier:
    """Only private in-stream candidates. No cross-session loading or export."""
    def __init__(self, *, stream, principal, mode, policy):
        if policy not in ("ram4", "ram8", "scan", "index", "defer"):
            raise ValueError("policy")
        self._scope = dict(stream=stream, principal=principal, mode=mode)
        self._empty = RecheckSelector(**self._scope)
        self._hot = {}
        self.limit = 8 if policy == "ram8" else 4
        self._shelf = Shelf(policy != "scan") if policy in ("scan", "index", "defer") else None
        self._ghosts = bytearray() if policy == "defer" else None
        self.promotions = 0

    def clear(self):
        self._hot.clear()
        if self._ghosts is not None:
            self._ghosts.clear()
        self._empty = None
        if self._shelf is not None:
            self._shelf.clear()

    def _store(self, key, receipt):
        shelf = self._shelf
        if shelf.count:
            shelf.put(tag(key), receipt)
            return
        if len(self._hot) < self.limit:
            return
        # In deferred mode, wait for evidence that a fifth to eighth
        # recent key will actually be needed again. No receipt in this list.
        code = tag(key)
        if self._ghosts is not None:
            if code not in self._ghosts:
                if len(self._ghosts) == SLOTS - self.limit:
                    del self._ghosts[0]
                self._ghosts.append(tag(next(iter(self._hot))))
                return
            self._ghosts.clear()
        for saved_key, saved in self._hot.items():
            shelf.put(tag(saved_key), saved._receipt)
            if not shelf.count:
                return
        shelf.put(code, receipt)

    def step(self, case, cap, *, stream, principal):
        committed = False
        try:
            if (type(cap) is not int or cap < 0 or type(stream) is not str
                    or type(principal) is not str or stream != self._scope["stream"]
                    or principal != self._scope["principal"]):
                # Delegate the native validation/error without probing either tier.
                return RecheckSelector(**self._scope).step(case, cap, stream=stream, principal=principal)
            key = _exact_key(case)
            lane = self._hot.pop(key, None)
            cold = None
            if lane is None:
                lane = self._empty or RecheckSelector(**self._scope)
                self._empty = None
                if self._shelf is not None and self._shelf.count:
                    cold = self._shelf.get(tag(key))
                    if cold is not None:
                        lane._key, lane._receipt = key, cold
            result = lane.step(case, cap, stream=stream, principal=principal)
            if key is None or result.decision.status == "UNKNOWN":
                return result
            self._remember(key, result, cold)
            if len(self._hot) == self.limit:
                del self._hot[next(iter(self._hot))]
            self._hot[key] = lane
            committed = True
            return result
        finally:
            if not committed:
                self.clear()

    def _remember(self, key, result, cold):
        if self._shelf is not None:
            if result.full_calls:
                self._store(key, result.decision)
            elif cold is not None:
                self.promotions += 1
