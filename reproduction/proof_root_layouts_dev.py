"""#206: two dev encodings for the exact same direct-root LSRM/1 workset.

No serving, policy/ACL, portable receipt or format/performance decision.
"""
from dataclasses import dataclass
from enum import Enum

from logistream.core.ledger import MAX_EVENTS
from reproduction import proof_root_manifest_dev as m
from reproduction.rust_wire_interop import Cursor, u64


MAGIC = b"LSRA\x01"
MAX_BYTES = 2 * m.MAX_BYTES
MAX_ORIGINS = m.MAX_ROOTS * m.MAX_LEAVES


class Layout(Enum):
    FLAT = 0
    INTERNED = 1


@dataclass(frozen=True)
class Decoded:
    status: m.Match
    roots: tuple | None = None  # None isn't a successfully decoded empty workset.


def _prefix(reference):
    """Only called with LSRM/1 freshly regenerated from trusted inputs."""
    c = Cursor(reference)
    if c.take(len(m.MAGIC)) != m.MAGIC:
        raise RuntimeError("unexpected reference manifest schema")
    c.take(32)
    c.field()  # complete ground-v1 context
    c.atom()   # selected query, before the root count
    return reference[:c.pos]


def _header(layout, prefix):
    return MAGIC + bytes([layout.value]) + prefix[len(m.MAGIC):]


def _pair(origin):
    return u64(origin.raw) + u64(origin.admission)


def _body(layout, roots):
    out = bytearray()
    if layout is Layout.INTERNED:
        pool = sorted({o for r in roots for o in r.origins}, key=lambda o: (o.raw, o.admission))
        index = {o: i for i, o in enumerate(pool)}
        out.extend(u64(len(pool)))
        for o in pool:
            out.extend(_pair(o))
    out.extend(u64(len(roots)))
    for r in roots:
        out.extend(u64(r.rule) + u64(len(r.origins)))
        for o in r.origins:
            out.extend(_pair(o) if layout is Layout.FLAT else u64(index[o]))
    return bytes(out)


def encode(layout, *, ledger, tip, query, rules, roots):
    """Encode only paths independently checked against the caller's current pin."""
    if type(layout) is not Layout:
        raise m.InvalidManifest("unrecognized layout")
    reference = m.encode(ledger, tip, query, rules, roots)
    frame = _header(layout, _prefix(reference)) + _body(layout, roots)
    if len(frame) > MAX_BYTES:
        raise m.InvalidManifest("layout byte limit exceeded")
    return frame


def _read_pair(c):
    raw, admission = c.integer(), c.integer()
    if not 1 <= raw < admission <= MAX_EVENTS:
        raise ValueError("origin bounds")
    return m.Origin(raw, admission)


def _read_body(data, layout):
    c = Cursor(data)
    pool = None
    if layout is Layout.INTERNED:
        count = c.integer()
        if count > MAX_ORIGINS:
            raise ValueError("origin count")
        pool = tuple(_read_pair(c) for _ in range(count))
    n_roots = c.integer()
    if n_roots > m.MAX_ROOTS:
        raise ValueError("root count")
    roots = []
    for _ in range(n_roots):
        rule, n_leaves = c.integer(), c.integer()
        if not 1 <= n_leaves <= m.MAX_LEAVES:
            raise ValueError("leaf count")
        leaves = []
        for _ in range(n_leaves):
            if pool is None:
                origin = _read_pair(c)
            else:
                idx = c.integer()
                if idx >= len(pool):
                    raise ValueError("bad origin index")
                origin = pool[idx]
            leaves.append(origin)
        roots.append(m.Root(rule, tuple(leaves)))
    if c.pos != len(data):
        raise ValueError("trailing bytes")
    return tuple(roots)


def decode(layout, candidate, *, ledger, tip, query, rules, expected_roots,
           history_version=None, history_digest=None):
    """Decode actual candidate roots and demand exact workset and byte equality.

    The caller supplies the whole expected workset. Candidate bytes choose
    neither the layout nor any trusted context or expected roots. The optional
    historical selection is caller-owned and validates the full current chain.
    """
    if type(layout) is not Layout:
        return Decoded(m.Match.INVALID_EXPECTATION)
    if type(candidate) is not bytes or not 0 < len(candidate) <= MAX_BYTES:
        return Decoded(m.Match.DIFFERENT)
    try:
        reference = m.encode(ledger, tip, query, rules, expected_roots,
                             history_version=history_version, history_digest=history_digest)
    except m.MissingHistory:
        return Decoded(m.Match.HISTORY_UNAVAILABLE)
    except m.InvalidManifest:
        return Decoded(m.Match.INVALID_EXPECTATION)
    prefix = _prefix(reference)
    header = _header(layout, prefix)
    if not candidate.startswith(header):
        return Decoded(m.Match.DIFFERENT)
    data = candidate[len(header):]
    try:
        roots = _read_body(data, layout)
    except ValueError:
        return Decoded(m.Match.DIFFERENT)
    # The flat expansion uses the existing LSRM/1 root suffix; it must equal
    # the whole independently admitted manifest, not merely prove the query.
    if prefix + _body(Layout.FLAT, roots) != reference:
        return Decoded(m.Match.DIFFERENT)
    # Reject alternate encodings of the same roots, e.g. unused/reordered pool
    # entries or duplicated origins with all indices adjusted to compensate.
    if _body(layout, roots) != data:
        return Decoded(m.Match.DIFFERENT)
    return Decoded(m.Match.SAME, roots)
