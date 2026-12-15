"""#206: layout-neutral manifest for bounded direct ground proof alternatives.

A comparison harness, not an archive, proof credential, or layout size model.
"""
from dataclasses import dataclass
from enum import Enum
import re
from sqlite3 import Error as StorageError

from logistream.core.ledger import Ledger, MAX_EVENTS, parse
from logistream.core.semantic_core import Snapshot, valid, verify
from reproduction.rust_wire_interop import atom, snapshot_bytes, u64


MAGIC = b"LSRM\x01"
MAX_RULES = 8
MAX_ROOTS = 8
MAX_LEAVES = 8
MAX_TOKEN = 16
MAX_BYTES = 16_384
HEX_TIP = re.compile("[0-9a-f]{64}")


@dataclass(frozen=True)
class Origin:
    raw: int                       # original record ordinal, one-based
    admission: int                 # active ADMIT event ordinal, one-based


@dataclass(frozen=True)
class Root:
    rule: int                      # index in the caller's trusted ordered rules
    origins: tuple                 # one Origin per premise, in rule order


class InvalidManifest(ValueError):
    """The proposed semantic workset or trusted constraints are unsupported."""


class MissingHistory(ValueError):
    """The caller-selected history cannot be checked at the selected tip."""


class Match(Enum):
    SAME = "same"
    DIFFERENT = "different"
    HISTORY_UNAVAILABLE = "history unavailable"
    INVALID_EXPECTATION = "invalid expectation"


def _atom(a):
    return valid(a) and all(len(x) <= MAX_TOKEN for x in a[1:])


def _rules(rules):
    if (type(rules) is not tuple or len(rules) > MAX_RULES
            or any(type(r) is not tuple or len(r) != 2 or not _atom(r[0])
                   or type(r[1]) is not tuple or not 1 <= len(r[1]) <= MAX_LEAVES
                   or not all(_atom(a) for a in r[1]) or len(set(r[1])) != len(r[1])
                   for r in rules)
            or len(set(rules)) != len(rules)):
        raise InvalidManifest("unsupported rules")


def _root_keys(roots, n_rules):
    """Validate exact types *before* using equality, sets, or integer encoding."""
    if type(roots) is not tuple or len(roots) > MAX_ROOTS:
        raise InvalidManifest("invalid root collection")
    keys = []
    for root in roots:
        if (type(root) is not Root or type(root.rule) is not int or not 0 <= root.rule < n_rules
                or type(root.origins) is not tuple or not 1 <= len(root.origins) <= MAX_LEAVES):
            raise InvalidManifest("invalid root shape")
        leaves = []
        for o in root.origins:
            if (type(o) is not Origin or type(o.raw) is not int or type(o.admission) is not int
                    or not 1 <= o.raw < o.admission <= MAX_EVENTS):
                raise InvalidManifest("invalid origin shape")
            leaves.append((o.raw, o.admission))
        if len(set(leaves)) != len(leaves):
            raise InvalidManifest("duplicate leaf occurrence")
        key = (root.rule, tuple(leaves))
        if keys and keys[-1] >= key:
            raise InvalidManifest("root keys must be unique and increasing")
        keys.append(key)
    return keys


def encode(ledger, tip, query, rules, roots, *, history_version=None, history_digest=None):
    """Regenerate canonical bytes from the actual current ledger and workset.

    The caller chooses the ledger, its current tip, and the rules and query.
    Historical mode additionally requires a version and independent prefix pin;
    the current tip must still authenticate the complete local chain.
    The complete source history is checked, even for an empty root workset.
    The existing ground checker verifies each source-qualified direct path.
    """
    if type(ledger) is not Ledger or type(tip) is not str or not HEX_TIP.fullmatch(tip):
        raise MissingHistory("missing local ledger or trusted tip")
    historical = history_version is not None or history_digest is not None
    if historical and (type(history_version) is not int or history_version < 0
                       or type(history_digest) is not str or not HEX_TIP.fullmatch(history_digest)
                       or history_digest == tip):
        raise InvalidManifest("invalid or non-historical prefix selection")
    if not _atom(query):
        raise InvalidManifest("invalid query")
    _rules(rules)
    keys = _root_keys(roots, len(rules))
    try:
        in_transaction = ledger.db.in_transaction
    except StorageError as exc:
        raise MissingHistory("unavailable ledger") from exc
    if in_transaction:
        raise MissingHistory("current ledger is in a caller transaction")
    try:
        loaded = ledger.read(tip, history_version) if historical else ledger.read(tip)
    except (TypeError, ValueError, StorageError) as exc:
        # A persisted JSON scalar/list or malformed Record mapping may fail
        # Ledger's Record construction before it compares the pinned digest.
        raise MissingHistory("unavailable or changed ledger") from exc
    source, records, digest = loaded
    if historical and digest != history_digest:
        raise MissingHistory("selected prefix differs from independent pin")
    bound_tip = history_digest if historical else tip
    context = Snapshot(source.version, source.facts, rules)
    context_bytes = snapshot_bytes(context)
    # Ledger.read has already checked the source events, references, and pin.
    # Take the exact current activation of each raw ordinal, not any old ADMIT.
    latest = {r.ref: (i, r.status) for i, r in enumerate(records, 1) if r.ref}
    out = bytearray(MAGIC + bytes.fromhex(bound_tip) + u64(len(context_bytes)) + context_bytes)
    out.extend(atom(query) + u64(len(keys)))
    for rule, origins in keys:
        nodes = []
        for raw, generation in origins:
            if latest.get(raw) != (generation, "ADMIT"):
                raise InvalidManifest("origin is not active at the selected tip")
            nodes.append((parse(records[raw - 1].raw, "parent"), -1, ()))
        nodes.append((query, rule, tuple(range(len(origins)))))
        if not verify(context, context.identity, query, tuple(nodes), MAX_LEAVES + 1):
            raise InvalidManifest("root does not prove the selected query with these ordered origins")
        out.extend(u64(rule) + u64(len(origins)))
        for raw, generation in origins:
            out.extend(u64(raw) + u64(generation))
    if len(out) > MAX_BYTES:
        raise InvalidManifest("manifest byte bound exceeded")
    return bytes(out)


def compare(candidate, *, ledger, tip, query, rules, expected_roots,
            history_version=None, history_digest=None):
    """Match bytes to an independently chosen, freshly checked workset.

    Never use candidate bytes to choose what to verify or allocate. A match is
    only semantic workset equality for this local finite context, not proof of
    the truth/authenticity of the source, absence, or authority to publish.
    """
    if type(candidate) is not bytes or not 0 < len(candidate) <= MAX_BYTES:
        return Match.DIFFERENT
    try:
        expected = encode(ledger, tip, query, rules, expected_roots,
                          history_version=history_version, history_digest=history_digest)
    except MissingHistory:
        return Match.HISTORY_UNAVAILABLE
    except InvalidManifest:
        return Match.INVALID_EXPECTATION
    return Match.SAME if candidate == expected else Match.DIFFERENT
